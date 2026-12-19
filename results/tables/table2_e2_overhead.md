# Table II: E2 Fine-Grained System Overhead (`n=20`, `100k tx/s`, `180s` steady-state)

| Mode | Protocol | Primary/Node RSS Mean (Peak) | Evidence State | Final-Check CPU (`µs/call`) | GC CPU (`µs/call`) | ABA CPU / BW Share | Disk Usage (180s) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **A0** | **Orca-B** | 88.2 MB (138.6 MB) | 5.65 MB | 0.77% (16.5 µs) | 0.53% (892 µs) | 0.04% / 2.22% | 0.63 GB (RocksDB) |
| **A0** | **Orca-A** | 74.3 MB (119.5 MB) | 4.46 MB | 0.76% (11.3 µs) | 0.46% (1,527 µs) | — | 0.63 GB (RocksDB) |
| **A0** | Bullshark | 21.2 MB (30.1 MB)* | 0.10 MB | 0.08% (23.9 µs) | 0.01% (5.4 µs) | — | 0.65 GB (RocksDB) |
| **A0** | DAG-Rider | 21.9 MB (32.3 MB)* | 0.19 MB | 0.11% (32.6 µs) | 0.03% (9.7 µs) | — | 0.65 GB (RocksDB) |
| **A0** | Mysticeti | **4,894 MB (6,438 MB)** | N/A (monolithic) | N/A | N/A | — | **12.11 GB (WAL)** |
| **A0** | Mahi-Mahi | **6,396 MB (9,204 MB)** | N/A (monolithic) | N/A | N/A | — | **12.21 GB (WAL)** |
| **A1** | **Orca-B** | 46.4 MB (63.9 MB) | 3.60 MB | 0.09% (6.7 µs) | 0.08% (383 µs) | 0.07% / 0.15% | 1.54 GB (RocksDB) |
| **A1** | **Orca-A** | 43.6 MB (61.1 MB) | 2.91 MB | 0.43% (21.9 µs) | 0.08% (986 µs) | — | 1.54 GB (RocksDB) |
| **A1** | Bullshark | 17.2 MB (20.1 MB)* | 0.09 MB | 0.03% (41.5 µs) | <0.01% (5.2 µs) | — | 0.20 GB (RocksDB) |
| **A1** | DAG-Rider | 18.4 MB (22.5 MB)* | 0.15 MB | 0.05% (38.2 µs) | 0.01% (8.0 µs) | — | 0.41 GB (RocksDB) |
| **A1** | Mysticeti | **4,019 MB (5,200 MB)** | N/A (monolithic) | N/A | N/A | — | **8.62 GB (WAL)** |
| **A1** | Mahi-Mahi | **4,278 MB (5,575 MB)** | N/A (monolithic) | N/A | N/A | — | **8.69 GB (WAL)** |
| **A3** | **Orca-B** | 56.1 MB (82.4 MB) | 3.90 MB | 0.20% (7.7 µs) | 0.17% (491 µs) | 0.12% / 0.48% | 1.33 GB (RocksDB) |
| **A3** | **Orca-A** | 53.0 MB (78.4 MB) | 3.14 MB | 0.69% (19.7 µs) | 0.18% (1,103 µs) | — | 1.33 GB (RocksDB) |
| **A3** | Mysticeti | **11,767 MB (22,198 MB)** | N/A (monolithic) | N/A | N/A | — | **10.80 GB (WAL)** |
| **A3** | Mahi-Mahi | **11,686 MB (21,749 MB)** | N/A (monolithic) | N/A | N/A | — | **10.92 GB (WAL)** |
| **A5** | **Orca-B** | 35.2 MB (52.3 MB) | 2.83 MB | 0.03% (8.9 µs) | 0.01% (155 µs) | 0.06% / 0.05% | 0.64 GB (RocksDB) |
| **A5** | **Orca-A** | 33.6 MB (50.4 MB) | 2.22 MB | 0.28% (60.7 µs) | 0.01% (825 µs) | — | 0.64 GB (RocksDB) |
| **A5** | Mysticeti | **8,994 MB (17,728 MB)** | N/A (monolithic) | N/A | N/A | — | **8.17 GB (WAL)** |
| **A5** | Mahi-Mahi | **9,003 MB (17,841 MB)** | N/A (monolithic) | N/A | N/A | — | **8.22 GB (WAL)** |

> `*` Certified Narwhal protocols report Primary-node RSS (each primary runs alongside one Worker process at ~208 MB RSS); Uncertified DAGs run as a single monolithic process. Bullshark/DAG-Rider A0/A1 RSS rows were collected via the `60s` E2 probe using the identical locked binary.
