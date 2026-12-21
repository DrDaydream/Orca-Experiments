// Copyright(C) Facebook, Inc. and its affiliates.
use crate::adversary;
use crate::messages::{Certificate, Header};
use crate::primary::Round;
use config::{Committee, WorkerId};
use crypto::Hash as _;
use crypto::{Digest, PublicKey, SignatureService};
use log::debug;
#[cfg(feature = "benchmark")]
use log::info;
use tokio::sync::mpsc::{Receiver, Sender};
use tokio::time::{sleep, Duration, Instant};

/// Strong parents, weak edges, virtual edges, and the completed round.
pub type ProposerMessage = (Vec<Digest>, Vec<Digest>, Vec<Digest>, Round);

#[cfg(test)]
#[path = "tests/proposer_tests.rs"]
pub mod proposer_tests;

/// The proposer creates new headers and send them to the core for broadcasting and further processing.
pub struct Proposer {
    /// The public key of this primary.
    name: PublicKey,
    /// Cached decision for the current round.
    silent: bool,
    /// Service to sign headers.
    signature_service: SignatureService,
    /// The size of the headers' payload.
    header_size: usize,
    /// The maximum delay to wait for batches' digests.
    max_header_delay: u64,

    /// Receives the parents to include in the next header (along with their round number).
    rx_core: Receiver<ProposerMessage>,
    /// Receives the batches' digests from our workers.
    rx_workers: Receiver<(Digest, WorkerId)>,
    /// Sends newly created headers to the `Core`.
    tx_core: Sender<Header>,

    /// The current round of the dag.
    round: Round,
    /// Holds the certificates' ids waiting to be included in the next header.
    last_parents: Vec<Digest>,
    last_weak_edges: Vec<Digest>,
    last_virtual_edges: Vec<Digest>,
    /// Holds the batches' digests waiting to be included in the next header.
    digests: Vec<(Digest, WorkerId)>,
    /// Keeps track of the size (in bytes) of batches' digests that we received so far.
    payload_size: usize,
}

impl Proposer {
    #[allow(clippy::too_many_arguments)]
    pub fn spawn(
        name: PublicKey,
        committee: &Committee,
        signature_service: SignatureService,
        header_size: usize,
        max_header_delay: u64,
        rx_core: Receiver<ProposerMessage>,
        rx_workers: Receiver<(Digest, WorkerId)>,
        tx_core: Sender<Header>,
    ) {
        let genesis = Certificate::genesis(committee)
            .iter()
            .map(|x| x.digest())
            .collect();

        tokio::spawn(async move {
            Self {
                name,
                silent: false,
                signature_service,
                header_size,
                max_header_delay,
                rx_core,
                rx_workers,
                tx_core,
                round: 1,
                last_parents: genesis,
                last_weak_edges: Vec::new(),
                last_virtual_edges: Vec::new(),
                digests: Vec::with_capacity(2 * header_size),
                payload_size: 0,
            }
            .run()
            .await;
        });
    }

    fn compute_silence(&self, round: Round) -> bool {
        adversary::fixed_silence(self.name, round).unwrap_or(false)
    }

    async fn enter_round(&mut self, round: Round) {
        self.round = round;
        self.silent = self.compute_silence(round);
    }

    async fn apply_parents(
        &mut self,
        parents: Vec<Digest>,
        weak_edges: Vec<Digest>,
        virtual_edges: Vec<Digest>,
        round: Round,
    ) {
        let next = round + 1;
        if next < self.round || (next == self.round && self.last_parents.is_empty()) {
            return;
        }
        if next > self.round {
            self.enter_round(next).await;
            debug!("Dag moved to round {}", self.round);
        }

        // Signal that we have enough parent certificates to propose a new header.
        self.last_parents = parents;
        self.last_weak_edges = weak_edges;
        self.last_virtual_edges = virtual_edges;
    }

    fn max_batches_per_header(&self) -> usize {
        if self.header_size == 0 {
            return usize::MAX;
        }
        // LemonShark Appendix E.2: cap each block at `header_size` bytes (~32 batches for 1000B).
        self.header_size.saturating_add(31) / 32
    }

    fn drain_worker_digests(&mut self, drain_to_cap: bool) {
        let cap = self.max_batches_per_header();
        while self.digests.len() < cap && (drain_to_cap || self.payload_size < self.header_size) {
            match self.rx_workers.try_recv() {
                Ok((digest, worker_id)) => {
                    #[cfg(feature = "benchmark")]
                    info!(
                        "Benchmark proposer received batch {:?} worker {}",
                        digest, worker_id
                    );
                    self.payload_size += digest.size();
                    self.digests.push((digest, worker_id));
                }
                Err(_) => break,
            }
        }
    }

    async fn make_header(&mut self) {
        // Cap each header's payload at `header_size` so a transient stall cannot
        // snowball into oversized headers with dozens of missing-batch dependencies.
        let take = self.digests.len().min(self.max_batches_per_header());
        let batch: Vec<_> = self.digests.drain(..take).collect();
        self.payload_size = self.digests.iter().map(|(d, _)| d.size()).sum();

        // Make a new header.
        let header = Header::new(
            self.name,
            self.round,
            batch.into_iter().collect(),
            self.last_parents.drain(..).collect(),
            self.last_weak_edges.drain(..).collect(),
            self.last_virtual_edges.drain(..).collect(),
            &mut self.signature_service,
        )
        .await;
        debug!("Created {:?}", header);

        #[cfg(feature = "benchmark")]
        info!(
            "Header created round {} digest {:?}",
            header.round,
            header.digest()
        );

        #[cfg(feature = "benchmark")]
        for digest in header.payload.keys() {
            // NOTE: This log entry is used to compute performance.
            info!("Created {} -> {:?}", header, digest);
        }

        // Send the new header to the `Core` that will broadcast and process it.
        self.tx_core
            .send(header)
            .await
            .expect("Failed to send header");
    }

    // Main loop listening to incoming messages.
    pub async fn run(&mut self) {
        debug!("Dag starting at round {}", self.round);
        self.enter_round(self.round).await;

        let timer = sleep(Duration::from_millis(self.max_header_delay));
        tokio::pin!(timer);
        let profile_timer = sleep(Duration::from_millis(0));
        tokio::pin!(profile_timer);
        let mut waiting_for_profile = false;
        let mut profile_delay_armed_round: Round = 0;

        loop {
            // Check if we can propose a new header. We propose when we have a quorum of
            // parent certificates and:
            // 1. We collected `header_size` bytes of batch digests;
            // 2. A completed DAG round (`round > 1`) already has local batch digests ready
            //    (decoupled from `max_header_delay` so batches do not idle behind the timer);
            // 3. The `max_header_delay` timer elapsed (keeps empty/low-load DAG rounds alive).
            let enough_parents = !self.last_parents.is_empty();
            let enough_digests = self.payload_size >= self.header_size;
            let has_digests = !self.digests.is_empty();
            let timer_expired = timer.is_elapsed();

            let ready_to_propose = enough_parents
                && (timer_expired
                    || enough_digests
                    || (!self.silent && self.round > 1 && has_digests));

            if ready_to_propose && !self.silent {
                if waiting_for_profile {
                    if profile_timer.is_elapsed() {
                        waiting_for_profile = false;
                        // Satisfy the current (possibly advanced) round so we immediately
                        // propose with the latest parents instead of re-arming a fresh delay.
                        profile_delay_armed_round = self.round;
                    }
                } else if profile_delay_armed_round != self.round {
                    profile_delay_armed_round = self.round;
                    if let Some(delay_ms) = adversary::proposal_delay_ms(self.name, self.round) {
                        debug!(
                            "BENCH_PROPOSAL_DELAY round={} delay_ms={}",
                            self.round, delay_ms
                        );
                        profile_timer
                            .as_mut()
                            .reset(Instant::now() + Duration::from_millis(delay_ms));
                        waiting_for_profile = true;
                    }
                }
            } else if !enough_parents || self.silent {
                waiting_for_profile = false;
            }

            if ready_to_propose && !waiting_for_profile {
                if self.silent {
                    // Consume this round's parent set so an elapsed timer does
                    // not spin. Keep payload digests for the next round.
                    self.last_parents.clear();
                    self.last_weak_edges.clear();
                    self.last_virtual_edges.clear();
                } else {
                    // Drain any immediately ready batch digests up to the burst cap so
                    // transient stalls clear in one round instead of snowballing E2E delay.
                    self.drain_worker_digests(true);
                    // Make a new header.
                    self.make_header().await;
                }

                waiting_for_profile = false;
                // Reschedule the timer and re-evaluate loop state before polling select!.
                let deadline = Instant::now() + Duration::from_millis(self.max_header_delay);
                timer.as_mut().reset(deadline);
                continue;
            }

            tokio::select! {
                Some((parents, weak_edges, virtual_edges, round)) = self.rx_core.recv() => {
                    self.apply_parents(parents, weak_edges, virtual_edges, round).await;
                    while let Ok((parents, weak_edges, virtual_edges, round)) = self.rx_core.try_recv() {
                        self.apply_parents(parents, weak_edges, virtual_edges, round).await;
                    }
                }
                Some((digest, worker_id)) = self.rx_workers.recv() => {
                    #[cfg(feature = "benchmark")]
                    info!("Benchmark proposer received batch {:?} worker {}", digest, worker_id);
                    self.payload_size += digest.size();
                    self.digests.push((digest, worker_id));
                    self.drain_worker_digests(false);
                }
                () = &mut profile_timer, if waiting_for_profile => {
                    waiting_for_profile = false;
                    profile_delay_armed_round = self.round;
                }
                () = &mut timer, if !timer_expired => {
                    // Nothing to do.
                }
            }
        }
    }
}
