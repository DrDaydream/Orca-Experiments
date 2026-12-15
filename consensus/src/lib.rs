// Copyright(C) Facebook, Inc. and its affiliates.
use config::{Committee, Stake};
use crypto::Hash as _;
use crypto::{Digest, PublicKey};
use log::{debug, info, log_enabled, warn};
use primary::{
    elect_fallback_coin_leader, Certificate, CoinShare, Header, Round,
    BULLSHARK_FALLBACK_COIN_DOMAIN,
};
use std::cmp::max;
use std::collections::{HashMap, HashSet};
use tokio::sync::mpsc::{Receiver, Sender};

#[cfg(test)]
#[path = "tests/consensus_tests.rs"]
pub mod consensus_tests;

/// The representation of the DAG in memory.
type Dag = HashMap<Round, HashMap<PublicKey, (Digest, Certificate)>>;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum ConsensusMode {
    Steady,
    Fallback,
}

/// The state that needs to be persisted for crash-recovery.

/// Ultra-lightweight 5-second aggregated telemetry for runtime and memory overhead profiling:
/// runtime and storage costs of evidence retention, repeated finalization checks,
/// ABA, and garbage collection. Uses lock-free local counters + vDSO Instant::now().
struct E2OverheadTracker {
    last_report: std::time::Instant,
    final_checks: u64,
    final_check_us: u64,
    final_check_max_us: u64,
    aba_cpu_us: u64,
    gc_calls: u64,
    gc_us: u64,
    gc_max_us: u64,
    gc_pruned: u64,
}

impl E2OverheadTracker {
    fn new() -> Self {
        Self {
            last_report: std::time::Instant::now(),
            final_checks: 0,
            final_check_us: 0,
            final_check_max_us: 0,
            aba_cpu_us: 0,
            gc_calls: 0,
            gc_us: 0,
            gc_max_us: 0,
            gc_pruned: 0,
        }
    }

    #[inline]
    fn record_final_check(&mut self, us: u64) {
        self.final_checks = self.final_checks.saturating_add(1);
        self.final_check_us = self.final_check_us.saturating_add(us);
        if us > self.final_check_max_us {
            self.final_check_max_us = us;
        }
    }

    #[inline]
    #[allow(dead_code)]
    fn record_aba_cpu(&mut self, us: u64) {
        self.aba_cpu_us = self.aba_cpu_us.saturating_add(us);
    }

    #[inline]
    fn record_gc(&mut self, us: u64, pruned: u64) {
        self.gc_calls = self.gc_calls.saturating_add(1);
        self.gc_us = self.gc_us.saturating_add(us);
        if us > self.gc_max_us {
            self.gc_max_us = us;
        }
        self.gc_pruned = self.gc_pruned.saturating_add(pruned);
    }

    fn read_rss_kb() -> u64 {
        #[cfg(target_os = "linux")]
        {
            if let Ok(status) = std::fs::read_to_string("/proc/self/status") {
                for line in status.lines() {
                    if let Some(rest) = line.strip_prefix("VmRSS:") {
                        if let Some(val) = rest.split_whitespace().next() {
                            if let Ok(kb) = val.parse::<u64>() {
                                return kb;
                            }
                        }
                    }
                }
            }
        }
        0
    }

    #[allow(clippy::too_many_arguments)]
    fn maybe_report(
        &mut self,
        evidence_entries: usize,
        evidence_est_kb: usize,
        aba_instances: usize,
        aba_active: usize,
        aba_est_kb: usize,
    ) {
        let elapsed_ms = self.last_report.elapsed().as_millis() as u64;
        if elapsed_ms < 5_000 {
            return;
        }
        #[cfg(feature = "benchmark")]
        {
            let rss_kb = Self::read_rss_kb();
            info!(
                "E2_OVERHEAD window_ms={} rss_kb={} evidence_entries={} evidence_est_kb={} final_checks={} final_check_us={} final_check_max_us={} aba_instances={} aba_active={} aba_cpu_us={} aba_est_kb={} gc_calls={} gc_us={} gc_max_us={} gc_pruned={}",
                elapsed_ms,
                rss_kb,
                evidence_entries,
                evidence_est_kb,
                self.final_checks,
                self.final_check_us,
                self.final_check_max_us,
                aba_instances,
                aba_active,
                self.aba_cpu_us,
                aba_est_kb,
                self.gc_calls,
                self.gc_us,
                self.gc_max_us,
                self.gc_pruned
            );
        }
        self.last_report = std::time::Instant::now();
        self.final_checks = 0;
        self.final_check_us = 0;
        self.final_check_max_us = 0;
        self.aba_cpu_us = 0;
        self.gc_calls = 0;
        self.gc_us = 0;
        self.gc_max_us = 0;
        self.gc_pruned = 0;
    }
}

struct State {
    /// The last committed round.
    last_committed_round: Round,
    // Keeps the last committed round for each authority. This map is used to clean up the dag and
    // ensure we don't commit twice the same certificate.
    last_committed: HashMap<PublicKey, Round>,
    /// Keeps the latest committed certificate (and its parents) for every authority. Anything older
    /// must be regularly cleaned up through the function `update`.
    dag: Dag,
    /// Active consensus mode (automatic Steady <-> Fallback switching, or forced Fallback in A3/A5).
    mode: ConsensusMode,
    /// True when running under A3/A5 or legacy BULLSHARK_FAULTS > 0 (defaults to & stays in Fallback).
    forced_fallback: bool,
    /// Fallback rounds already committed or skipped by the active scheduler.
    resolved_fallback_rounds: HashSet<Round>,
    /// Piggybacked wave-round-4 coin shares indexed by target fallback leader round (`4w - 2`).
    fallback_coin_shares: HashMap<Round, HashMap<PublicKey, CoinShare>>,
    /// Fallback leaders revealed once >= 2f+1 valid coin shares for `target_round` arrived.
    revealed_fallback_leaders: HashMap<Round, PublicKey>,
    e2: E2OverheadTracker,
}

impl State {
    fn new(genesis: Vec<Certificate>, forced_fallback: bool) -> Self {
        let genesis = genesis
            .into_iter()
            .map(|x| (x.origin(), (x.digest(), x)))
            .collect::<HashMap<_, _>>();

        Self {
            last_committed_round: 0,
            last_committed: genesis.iter().map(|(x, (_, y))| (*x, y.round())).collect(),
            dag: [(0, genesis)].iter().cloned().collect(),
            mode: if forced_fallback {
                ConsensusMode::Fallback
            } else {
                ConsensusMode::Steady
            },
            forced_fallback,
            resolved_fallback_rounds: HashSet::new(),
            fallback_coin_shares: HashMap::new(),
            revealed_fallback_leaders: HashMap::new(),
            e2: E2OverheadTracker::new(),
        }
    }

    fn e2_evidence_stats(&self) -> (usize, usize) {
        let dag_n: usize = self.dag.values().map(HashMap::len).sum();
        let coin_n: usize = self.fallback_coin_shares.values().map(HashMap::len).sum();
        let entries = dag_n + coin_n + self.revealed_fallback_leaders.len() + self.resolved_fallback_rounds.len();
        let bytes = dag_n * 1536 + (coin_n + self.revealed_fallback_leaders.len() + self.resolved_fallback_rounds.len()) * 96;
        (entries, bytes / 1024)
    }

    fn maybe_report_e2(&mut self) {
        let (ev_n, ev_kb) = self.e2_evidence_stats();
        self.e2.maybe_report(ev_n, ev_kb, 0, 0, 0);
    }

    fn record_fallback_coin_share(
        &mut self,
        header: &Header,
        committee: &Committee,
    ) -> Option<Round> {
        if header.round < 5 || header.round % 4 != 1 {
            return None;
        }
        let target = header.round - 3;
        if self.revealed_fallback_leaders.contains_key(&target) {
            return None;
        }
        let share = header.coin_share.as_ref()?;
        if !share.verify_for_header(BULLSHARK_FALLBACK_COIN_DOMAIN, target, &header.author) {
            return None;
        }
        let entries = self.fallback_coin_shares.entry(target).or_default();
        if entries.insert(header.author, share.clone()).is_some() {
            return None;
        }
        let stake: Stake = entries.keys().map(|author| committee.stake(author)).sum();
        if stake >= committee.quorum_threshold() {
            let leader = elect_fallback_coin_leader(target, committee);
            self.revealed_fallback_leaders.insert(target, leader);
            debug!(
                "Bullshark fallback coin leader revealed for round {} after {} stake: {}",
                target, stake, leader
            );
            return Some(target);
        }
        None
    }

    /// Update and clean up internal state base on committed certificates.
    fn update(&mut self, certificate: &Certificate, gc_depth: Round) {
        let (before, _) = self.e2_evidence_stats();
        let t0 = std::time::Instant::now();
        self.update_inner(certificate, gc_depth);
        let (after, _) = self.e2_evidence_stats();
        self.e2.record_gc(t0.elapsed().as_micros() as u64, before.saturating_sub(after) as u64);
    }

    fn update_inner(&mut self, certificate: &Certificate, gc_depth: Round) {
        self.last_committed
            .entry(certificate.origin())
            .and_modify(|r| *r = max(*r, certificate.round()))
            .or_insert_with(|| certificate.round());

        let last_committed_round = *self.last_committed.values().max().unwrap();
        self.last_committed_round = last_committed_round;

        for (name, round) in &self.last_committed {
            self.dag.retain(|r, authorities| {
                authorities.retain(|n, _| n != name || r >= round);
                !authorities.is_empty() && r + gc_depth >= last_committed_round
            });
        }
        self.fallback_coin_shares
            .retain(|r, _| r.saturating_add(gc_depth) >= last_committed_round);
        self.revealed_fallback_leaders
            .retain(|r, _| r.saturating_add(gc_depth) >= last_committed_round);
        self.resolved_fallback_rounds
            .retain(|r| r.saturating_add(gc_depth) >= last_committed_round);
    }
}

pub struct Consensus {
    /// The committee information.
    committee: Committee,
    /// The depth of the garbage collector.
    gc_depth: Round,

    /// Receives new certificates from the primary. The primary should send us new certificates only
    /// if it already sent us its whole history.
    rx_primary: Receiver<Certificate>,
    /// Outputs the sequence of ordered certificates to the primary (for cleanup and feedback).
    tx_primary: Sender<Certificate>,
    /// Outputs the sequence of ordered certificates to the application layer.
    tx_output: Sender<Certificate>,

    /// The genesis certificates.
    genesis: Vec<Certificate>,
}

impl Consensus {
    fn forced_fallback_from_profile(_raw: &str) -> bool {
        // A3 and A5 now keep Steady Leader enabled (automatic Steady <-> Fallback
        // switching) while delaying every even-round Steady Leader by max_header_delay * 2.
        false
    }

    fn forced_fallback_enabled() -> bool {
        let pure_fallback = std::env::var("BULLSHARK_PURE_FALLBACK")
            .ok()
            .map_or(false, |v| {
                matches!(v.trim().to_ascii_lowercase().as_str(), "1" | "true" | "yes")
            });
        if pure_fallback {
            return true;
        }
        let legacy_dynamic = std::env::var("BULLSHARK_FAULTS")
            .ok()
            .and_then(|value| value.parse::<usize>().ok())
            .map_or(false, |faults| faults > 0);
        if legacy_dynamic {
            return true;
        }
        std::env::var("BULLSHARK_BENCH_PROPOSAL_PROFILE")
            .ok()
            .map_or(false, |raw| Self::forced_fallback_from_profile(&raw))
    }

    pub fn spawn(
        committee: Committee,
        gc_depth: Round,
        rx_primary: Receiver<Certificate>,
        tx_primary: Sender<Certificate>,
        tx_output: Sender<Certificate>,
    ) {
        tokio::spawn(async move {
            Self {
                committee: committee.clone(),
                gc_depth,
                rx_primary,
                tx_primary,
                tx_output,
                genesis: Certificate::genesis(&committee),
            }
            .run()
            .await;
        });
    }

    async fn run(&mut self) {
        // The consensus state (everything else is immutable).
        let mut state = State::new(self.genesis.clone(), Self::forced_fallback_enabled());

        // Listen to incoming certificates.
        while let Some(certificate) = self.rx_primary.recv().await {
            state.maybe_report_e2();
            debug!("Processing {:?}", certificate);
            let round = certificate.round();

            // Record any piggybacked fallback coin share carried on wave-round-4 headers.
            state.record_fallback_coin_share(&certificate.header, &self.committee);

            // Add the new certificate to the local storage.
            state
                .dag
                .entry(round)
                .or_insert_with(HashMap::new)
                .insert(certificate.origin(), (certificate.digest(), certificate));

            let round_stake: Stake = state
                .dag
                .get(&round)
                .map(|certificates| {
                    certificates
                        .values()
                        .map(|(_, cert)| self.committee.stake(&cert.origin()))
                        .sum()
                })
                .unwrap_or(0);

            let e2_check_t0 = std::time::Instant::now();
            self.evaluate_round(round, round_stake, &mut state).await;
            state.e2.record_final_check(e2_check_t0.elapsed().as_micros() as u64);
        }
    }

    async fn evaluate_round(&mut self, round: Round, round_stake: Stake, state: &mut State) {
            // 1. Steady-state fast path (2 rounds per steady leader).
            if state.mode == ConsensusMode::Steady {
                let r = round.saturating_sub(1);
                if r % 2 == 0 && r >= 2 && r > state.last_committed_round {
                    let steady_committed = if let Some((leader_digest, leader)) =
                        self.leader(r, &state.dag).cloned()
                    {
                        let stake: Stake = state
                            .dag
                            .get(&round)
                            .expect("We should have the whole history by now")
                            .values()
                            .filter(|(_, x)| x.header.parents.contains(&leader_digest))
                            .map(|(_, x)| self.committee.stake(&x.origin()))
                            .sum();
                        if stake >= self.committee.validity_threshold() {
                            debug!("Steady leader {:?} has enough support", leader);
                            self.commit_leader(&leader, false, state).await;
                            true
                        } else {
                            false
                        }
                    } else {
                        false
                    };
                    if steady_committed {
                        return;
                    }
                    // End of a 4-round wave (`round == 4w + 1`) with 2f+1 certificates and
                    // steady leader still uncommitted => switch to Fallback mode and evaluate
                    // the 2f+1 Fallback Coin Leader for round `round - 3`.
                    if round >= 5
                        && round % 4 == 1
                        && round_stake >= self.committee.quorum_threshold()
                    {
                        debug!(
                            "Steady wave failed at round {}; switching to Fallback mode",
                            round
                        );
                        state.mode = ConsensusMode::Fallback;
                    } else {
                        return;
                    }
                } else {
                    return;
                }
            }

            // 2. Asynchronous Fallback path (4 rounds per wave, 2f+1 Coin Leader).
            if round < 5 || round % 4 != 1 {
                return;
            }
            let leader_round = round - 3;
            if leader_round <= state.last_committed_round
                || state.resolved_fallback_rounds.contains(&leader_round)
            {
                return;
            }
            if round_stake < self.committee.quorum_threshold() {
                return;
            }
            let fallback_author = match state.revealed_fallback_leaders.get(&leader_round).copied()
            {
                Some(author) => author,
                None => return,
            };
            let selected = state
                .dag
                .get(&leader_round)
                .and_then(|row| row.get(&fallback_author))
                .cloned();
            let (_leader_digest, leader) = match selected {
                Some(x) => x,
                None => {
                    state.resolved_fallback_rounds.insert(leader_round);
                    #[cfg(feature = "benchmark")]
                    info!("Fallback outcome round {} outcome skip", leader_round);
                    return;
                }
            };
            let stake: Stake = state
                .dag
                .get(&round)
                .expect("We should have the whole history by now")
                .values()
                .filter(|(_, x)| self.linked(x, &leader, &state.dag))
                .map(|(_, x)| self.committee.stake(&x.origin()))
                .sum();
            if stake < self.committee.quorum_threshold() {
                debug!(
                    "Fallback coin leader {:?} does not have enough support",
                    leader
                );
                state.resolved_fallback_rounds.insert(leader_round);
                #[cfg(feature = "benchmark")]
                info!("Fallback outcome round {} outcome skip", leader_round);
                return;
            }
            state.resolved_fallback_rounds.insert(leader_round);
            #[cfg(feature = "benchmark")]
            info!("Fallback outcome round {} outcome commit", leader_round);
            self.commit_leader(&leader, true, state).await;
            if !state.forced_fallback {
                debug!(
                    "Fallback coin leader committed for round {}; returning to Steady mode",
                    leader_round
                );
                state.mode = ConsensusMode::Steady;
            }
    }

    async fn commit_leader(
        &mut self,
        leader: &Certificate,
        fallback_path: bool,
        state: &mut State,
    ) {
        let mut sequence = Vec::new();
        #[cfg(feature = "benchmark")]
        let trigger_digest = leader.digest();
        #[cfg(feature = "benchmark")]
        let trigger_header_digest = leader.header.digest();
        let leaders_to_commit = self.order_leaders(leader, fallback_path, state);
        for leader in leaders_to_commit.iter().rev() {
            #[cfg(feature = "benchmark")]
            info!(
                "Leader path stats leader {:?} path {}",
                leader.header.digest(),
                if fallback_path {
                    "fallback"
                } else if leader.digest() == trigger_digest {
                    "steady"
                } else {
                    "fallback"
                }
            );
            // Starting from the oldest leader, flatten the sub-dag referenced by the leader.
            for x in self.order_dag(leader, state) {
                // Update and clean up internal state.
                state.update(&x, self.gc_depth);

                // Add the certificate to the sequence.
                sequence.push(x);
            }
        }

        // Log the latest committed round of every authority (for debug).
        if log_enabled!(log::Level::Debug) {
            for (name, round) in &state.last_committed {
                debug!("Latest commit of {}: Round {}", name, round);
            }
        }

        // Output the sequence in the right order.
        #[cfg(feature = "benchmark")]
        for certificate in &sequence {
            let is_leader = if fallback_path {
                certificate.header.digest() == trigger_header_digest
            } else {
                certificate.round() % 2 == 0
                    && certificate.origin() == self.committee.leader((certificate.round() / 2) as usize)
            };
            if !is_leader {
                info!(
                    "Header rule-ordered round {} digest {:?}",
                    certificate.round(),
                    certificate.header.digest()
                );
            }
        }
        for certificate in sequence {
            #[cfg(not(feature = "benchmark"))]
            info!("Committed {}", certificate.header);

            #[cfg(feature = "benchmark")]
            info!(
                "Header committed round {} digest {:?} leader {}",
                certificate.round(),
                certificate.header.digest(),
                if fallback_path {
                    certificate.header.digest() == trigger_header_digest
                } else {
                    certificate.round() % 2 == 0
                        && certificate.origin()
                            == self.committee.leader((certificate.round() / 2) as usize)
                }
            );

            #[cfg(feature = "benchmark")]
            for digest in certificate.header.payload.keys() {
                // NOTE: This log entry is used to compute performance.
                info!("Committed {} -> {:?}", certificate.header, digest);
            }

            self.tx_primary
                .send(certificate.clone())
                .await
                .expect("Failed to send certificate to primary");

            if let Err(e) = self.tx_output.send(certificate).await {
                warn!("Failed to output certificate: {}", e);
            }
        }
    }

    /// Returns the certificate (and the certificate's digest) originated by the leader of the
    /// specified round (if any).
    fn leader<'a>(&self, round: Round, dag: &'a Dag) -> Option<&'a (Digest, Certificate)> {
        // TODO: We should elect the leader of round r-2 using the common coin revealed at round r.
        // At this stage, we are guaranteed to have 2f+1 certificates from round r (which is enough to
        // compute the coin). We currently just use round-robin.
        #[cfg(test)]
        let seed = 0;
        #[cfg(not(test))]
        let seed = round / 2;

        // Elect the steady-state leader.
        let leader = self.committee.leader(seed as usize);

        // Return its certificate and the certificate's digest.
        dag.get(&round).map(|x| x.get(&leader)).flatten()
    }

    /// Returns the revealed fallback coin leader certificate for wave-round-1 `first_round`.
    fn revealed_fallback_leader<'a>(
        &self,
        first_round: Round,
        state: &'a State,
    ) -> Option<&'a (Digest, Certificate)> {
        let author = state.revealed_fallback_leaders.get(&first_round)?;
        state.dag.get(&first_round).and_then(|row| row.get(author))
    }

    /// Order the past leaders that we didn't already commit.
    fn order_leaders(
        &self,
        leader: &Certificate,
        fallback_path: bool,
        state: &State,
    ) -> Vec<Certificate> {
        let mut to_commit = vec![leader.clone()];
        let mut leader = leader;
        for r in (state.last_committed_round + 2..leader.round())
            .rev()
            .step_by(2)
        {
            if state.forced_fallback {
                if r % 4 != 2 {
                    continue;
                }
                let (_, prev_leader) = match self.revealed_fallback_leader(r, state) {
                    Some(x) => x,
                    None => continue,
                };
                if self.linked(leader, prev_leader, &state.dag) {
                    to_commit.push(prev_leader.clone());
                    leader = prev_leader;
                }
                continue;
            }

            let candidate = if fallback_path && r % 4 == 2 {
                self.revealed_fallback_leader(r, state)
                    .or_else(|| self.leader(r, &state.dag))
            } else {
                self.leader(r, &state.dag).or_else(|| {
                    if r % 4 == 2 {
                        self.revealed_fallback_leader(r, state)
                    } else {
                        None
                    }
                })
            };

            let (_, prev_leader) = match candidate {
                Some(x) => x,
                None => continue,
            };

            // Check whether there is a path between the last two leaders.
            if self.linked(leader, prev_leader, &state.dag) {
                to_commit.push(prev_leader.clone());
                leader = prev_leader;
            }
        }
        to_commit
    }

    /// Checks if there is a path between two leaders.
    fn linked(&self, leader: &Certificate, prev_leader: &Certificate, dag: &Dag) -> bool {
        let mut parents = vec![leader];
        for r in (prev_leader.round()..leader.round()).rev() {
            parents = dag
                .get(&(r))
                .expect("We should have the whole history by now")
                .values()
                .filter(|(digest, _)| parents.iter().any(|x| x.header.parents.contains(digest)))
                .map(|(_, certificate)| certificate)
                .collect();
        }
        parents.contains(&prev_leader)
    }

    /// Flatten the dag referenced by the input certificate. This is a classic depth-first search (pre-order):
    /// https://en.wikipedia.org/wiki/Tree_traversal#Pre-order
    fn order_dag(&self, leader: &Certificate, state: &State) -> Vec<Certificate> {
        debug!("Processing sub-dag of {:?}", leader);
        let mut ordered = Vec::new();
        let mut already_ordered = HashSet::new();

        let mut buffer = vec![leader];
        while let Some(x) = buffer.pop() {
            debug!("Sequencing {:?}", x);
            ordered.push(x.clone());
            for parent in &x.header.parents {
                let (digest, certificate) = match state
                    .dag
                    .get(&(x.round() - 1))
                    .map(|x| x.values().find(|(x, _)| x == parent))
                    .flatten()
                {
                    Some(x) => x,
                    None => continue, // We already ordered or GC up to here.
                };

                // We skip the certificate if we (1) already processed it or (2) we reached a round that we already
                // committed for this authority.
                let mut skip = already_ordered.contains(&digest);
                skip |= state
                    .last_committed
                    .get(&certificate.origin())
                    .map_or_else(|| false, |r| r == &certificate.round());
                if !skip {
                    buffer.push(certificate);
                    already_ordered.insert(digest);
                }
            }
        }

        // Ensure we do not commit garbage collected certificates.
        ordered.retain(|x| x.round() + self.gc_depth >= state.last_committed_round);

        // Ordering the output by round is not really necessary but it makes the commit sequence prettier.
        ordered.sort_by_key(|x| x.round());
        ordered
    }
}
