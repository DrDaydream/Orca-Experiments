// Copyright(C) Facebook, Inc. and its affiliates.
use super::*;
use std::fs;

#[tokio::test]
async fn create_store() {
    let path = ".db_test_create_store";
    let _ = fs::remove_dir_all(path);
    let store = Store::new(path);
    assert!(store.is_ok());
    let _ = fs::remove_dir_all(path);
}

#[tokio::test]
async fn read_write_value() {
    let path = ".db_test_read_write_value";
    let _ = fs::remove_dir_all(path);
    let mut store = Store::new(path).unwrap();
    let key = vec![0u8, 1u8, 2u8, 3u8];
    let value = vec![4u8, 5u8, 6u8, 7u8];
    assert!(store.read(key.clone()).await.unwrap().is_none());
    store.write(key.clone(), value.clone()).await;
    assert_eq!(store.read(key).await.unwrap(), Some(value));
    let _ = fs::remove_dir_all(path);
}

#[tokio::test]
async fn read_notify_value() {
    let path = ".db_test_read_notify_value";
    let _ = fs::remove_dir_all(path);
    let mut store = Store::new(path).unwrap();
    let key = vec![0u8, 1u8, 2u8, 3u8];
    let value = vec![4u8, 5u8, 6u8, 7u8];
    let mut reader = store.clone();
    let k = key.clone();
    let handle = tokio::spawn(async move { reader.notify_read(k).await.unwrap() });
    store.write(key, value.clone()).await;
    assert_eq!(handle.await.unwrap(), value);
    let _ = fs::remove_dir_all(path);
}

#[tokio::test]
async fn primary_store_matches_default_store() {
    let path = ".db_test_primary_store_default";
    let _ = fs::remove_dir_all(path);
    let mut primary = Store::new_primary(path).unwrap();
    let key = b"primary-k".to_vec();
    let val = b"primary-v".to_vec();
    primary.write(key.clone(), val.clone()).await;
    assert_eq!(primary.read(key).await.unwrap(), Some(val));
    let _ = fs::remove_dir_all(path);
}
