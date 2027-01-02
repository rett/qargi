# Errata of the check-record/2 conformance suite

There is no erratum in force. A change to how the suite reads the two documents of the specification (`README.md`) is written here, with its number, the section it reads and its fixtures. An erratum only narrows: after it, no run is conformant that was not before. `ERRATA.sha256` holds the sha256 of this file, and `run.sh --selftest` compares it.

The errata E1, E2 and E4 to E6 of version 1 are part of the text of version 2. This table says where each rule stands and which fixtures show it. "S" is the statement document; every other number is a section of the ledger document.

| Was | Section | Fixtures |
|---|---|---|
| E1: a machine that cannot overlay | 15 | Z05, Z29 |
| E2: the owner policy of the bootstrap rule | 10.5 | Y08 to Y28 |
| E4, 1: env ids | S 3.1, 10.3 | Y29 |
| E4, 2: a record lies where it belongs | 11.4, item 9 | O24 to O26, O30, O48, O49 |
| E4, 3: the objects as stored | 2.1 | O27, O28, Y23, Y30 |
| E4, 4: CI names what it trusts | 11.4 | O29, O47 |
| E4, 5: a bootstrap commit hides nothing | 10.4 | Y31 |
| E4, 6: a step cannot take back its output | 6.3 | S15 |
| E4, 7: no submodule in a subject | 6.1 | X12 |
| E4, 8: the whole history of the record ref | 11.4, item 8 | O31, O42, O48 |
| E4, 9: the tree supplies no tool | 6.3 | R22 to R24, R26, R27, T27, Z30 |
| E4, 10: the steps of the checks file | 11.1 | O32 |
| E4, 11: the bootstrap commit lands on the target | 10.4 | Y32, Y33 |
| E4, 12: no merge in the record ref | 11.4, item 10 | O33 |
| E4, 13: a commit keeps a valid trust set | 10.3; 11.4, item 11 | O34, X13, Y34 |
| E4, 14: records that CI could never verify | 6.1, step 3 | O35 |
| E4, 15: a second commit is not recorded for a remote | 9.6 | O04, O36, O37, O39, O41 |
| E4, 16: a second commit's records are not pushed | 9.7, rule 1 | O38, O40, O43, O44, M46, M50 |
| E5: rules without a fixture in the plan | 6.2, 6.4, 6.8; 12, step 5 | R25, Z31, L13, M23 |
| E6: `merge` lands the commit that it tested | 12; 9.7, rule 2 | M01, M05b, M05c, M08 to M10, M14, M15, M20, M24, M25, M28 to M55 |
