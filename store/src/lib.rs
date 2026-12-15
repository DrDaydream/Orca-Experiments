// Copyright(C) Facebook, Inc. and its affiliates.
use std::collections::{HashMap, VecDeque};
use std::time::{Duration, Instant};
use tokio::sync::mpsc::{channel, Sender};
use tokio::sync::oneshot;

#[cfg(test)]
#[path = "tests/store_tests.rs"]
pub mod store_tests;

pub type StoreError = rocksdb::Error;
type StoreResult<T> = Result<T, StoreError>;

type Key = Vec<u8>;
type Value = Vec<u8>;
type ReadWaiters = HashMap<Key, VecDeque<oneshot::Sender<StoreResult<Value>>>>;

pub enum StoreCommand {
    Write(Key, Value),
    Read(Key, oneshot::Sender<StoreResult<Option<Value>>>),
    NotifyRead(Key, oneshot::Sender<StoreResult<Value>>),
}

#[derive(Clone)]
pub struct Store {
    channel: Sender<StoreCommand>,
}

const STORE_CHANNEL_CAPACITY: usize = 100;

impl Store {
    /// Test-only actor injection for controlling storage acknowledgements.
    #[cfg(feature = "test-utils")]
    pub fn from_channel(channel: Sender<StoreCommand>) -> Self {
        Self { channel }
    }

    /// Open a RocksDB store using `DB::open_default` on a Tokio task with `channel(100)`,
    /// matching the baseline Narwhal/Bullshark storage configuration.
    pub fn new(path: &str) -> StoreResult<Self> {
        let db = rocksdb::DB::open_default(path)?;
        let mut obligations = ReadWaiters::new();
        let (tx, mut rx) = channel(STORE_CHANNEL_CAPACITY);
        tokio::spawn(async move {
            let mut next_prune = Instant::now() + Duration::from_secs(1);
            while let Some(command) = rx.recv().await {
                if !obligations.is_empty() && Instant::now() >= next_prune {
                    obligations.retain(|_, waiters| {
                        waiters.retain(|waiter| !waiter.is_closed());
                        !waiters.is_empty()
                    });
                    next_prune = Instant::now() + Duration::from_secs(1);
                }
                match command {
                    StoreCommand::Write(key, value) => {
                        let _ = db.put(&key, &value);
                        if let Some(mut senders) = obligations.remove(&key) {
                            while let Some(s) = senders.pop_front() {
                                let _ = s.send(Ok(value.clone()));
                            }
                        }
                    }
                    StoreCommand::Read(key, sender) => {
                        let response = db.get(&key);
                        let _ = sender.send(response);
                    }
                    StoreCommand::NotifyRead(key, sender) => {
                        let response = db.get(&key);
                        match response {
                            Ok(None) => obligations
                                .entry(key)
                                .or_insert_with(VecDeque::new)
                                .push_back(sender),
                            _ => {
                                let _ = sender.send(response.map(|x| x.unwrap()));
                            }
                        }
                    }
                }
            }
        });
        Ok(Self { channel: tx })
    }

    /// Primary store uses the exact same configuration as worker store (`open_default`, `channel(100)`).
    pub fn new_primary(path: &str) -> StoreResult<Self> {
        Self::new(path)
    }

    pub async fn write(&mut self, key: Key, value: Value) {
        if let Err(e) = self.channel.send(StoreCommand::Write(key, value)).await {
            panic!("Failed to send Write command to store: {}", e);
        }
    }

    pub async fn read(&mut self, key: Key) -> StoreResult<Option<Value>> {
        let (sender, receiver) = oneshot::channel();
        if let Err(e) = self.channel.send(StoreCommand::Read(key, sender)).await {
            panic!("Failed to send Read command to store: {}", e);
        }
        receiver
            .await
            .expect("Failed to receive reply to Read command from store")
    }

    pub async fn notify_read(&mut self, key: Key) -> StoreResult<Value> {
        let (sender, receiver) = oneshot::channel();
        if let Err(e) = self
            .channel
            .send(StoreCommand::NotifyRead(key, sender))
            .await
        {
            panic!("Failed to send NotifyRead command to store: {}", e);
        }
        receiver
            .await
            .expect("Failed to receive reply to NotifyRead command from store")
    }
}
