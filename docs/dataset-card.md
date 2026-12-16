# Network dataset card

## Source and selection

The acquired input is an existing 318,287,646-byte cleaned Parquet member from the private prototype archive. Preparation verifies its audited SHA-256 and reads data only. The supplier's capture dates are 3–7 July 2017. Author citation is Iman Sharafaldin, Arash Habibi Lashkari and Ali A. Ghorbani, “Toward Generating a New Intrusion Detection Dataset and Intrusion Traffic Characterization” (ICISSP, 2018). The provider requires citation for use or redistribution. [CIC-IDS2017](https://www.unb.ca/cic/datasets/ids-2017.html) · [CIC reuse policy](https://www.unb.ca/cic/datasets/)

| Candidate | Evidence and decision |
| --- | --- |
| Local CIC-IDS2017 derivative | Reused because its exact archived member already existed, the four selected columns can be produced locally, and it supports an immediate reproducible comparison. The prior cleaning process and original acquisition hashes remain unknown. |
| UNSW-NB15 | A separate synthetic/testbed dataset with a different feature pipeline. Retain for future external validation after acquisition, terms and feature parity review. [UNSW dataset page](https://research.unsw.edu.au/projects/unsw-nb15-dataset) |
| UQ NetFlow datasets | Useful flow-format alternative and independent stress test. Review each selected edition, license and mapping before acquisition or comparison. [UQ ML-based NIDS datasets](https://staff.itee.uq.edu.au/marius/NIDS_datasets/) |

## Prepared projection

Processing streams selected Parquet columns, drops invalid values, groups exact model input vectors, discards binary-label conflicts and retains one representative per remaining group. A stable seed-42 group hash partitions train, validation and test. A second hash deterministically caps the evaluated projection at 150,000 rows. No capture times or device/group IDs were present in the archived derivative. Capture-level independence remains unverified. A vector can represent several non-benign families. The report attributes that vector to one representative family.

| Split | Rows | Benign | Non-benign |
| --- | ---: | ---: | ---: |
| Training | 105,082 | 81,491 | 23,591 |
| Validation | 29,793 | 23,106 | 6,687 |
| Test | 15,125 | 11,745 | 3,380 |

The source contained 2,656,664 rows. There were 927,406 repeated rows under the feature projection before conflict removal and 33,197 rows in conflicting binary-label groups. The prepared data contains no repeated feature vectors across splits. Models use a shared [feature contract](../configs/models/network-features.json), and the [acquisition manifest](../data/manifests/cic-ids2017.json) records the source and prepared digests.

The four input fields are flow duration in microseconds, packets in each direction and destination port. Port is a potential testbed shortcut. Label imbalance, capture environment, traffic age, collection pipeline differences, historical cleaning, and unknown session overlap limit deployment claims. Treat the grouped split metrics as experiment results and examine authorized, contemporary benign traffic before relying on live scores.
