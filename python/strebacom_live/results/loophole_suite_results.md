## L1

|   lam | tier        |   support_needed | reachable   | safe_beta0   | safe_beta20   | safe_beta33   |
|------:|:------------|-----------------:|:------------|:-------------|:--------------|:--------------|
|  1    | provisional |            1.204 | False       | True         | True          | True          |
|  1    | economic    |            1.897 | False       | True         | True          | True          |
|  1    | absolute    |            2.996 | False       | True         | True          | True          |
|  2    | provisional |            0.602 | True        | True         | True          | False         |
|  2    | economic    |            0.949 | True        | True         | True          | True          |
|  2    | absolute    |            1.498 | False       | True         | True          | True          |
|  3    | provisional |            0.401 | True        | False        | False         | False         |
|  3    | economic    |            0.632 | True        | True         | True          | False         |
|  3    | absolute    |            0.999 | True        | True         | True          | True          |
|  4.47 | provisional |            0.269 | True        | False        | False         | False         |
|  4.47 | economic    |            0.424 | True        | False        | False         | False         |
|  4.47 | absolute    |            0.67  | True        | True         | True          | True          |
|  8    | provisional |            0.15  | True        | False        | False         | False         |
|  8    | economic    |            0.237 | True        | False        | False         | False         |
|  8    | absolute    |            0.374 | True        | False        | False         | False         |

## L2

|   Delta_ms |   detection_ms | provisional_final_before_detection   | economic_final_before_detection   | absolute_final_before_detection   |
|-----------:|---------------:|:-------------------------------------|:----------------------------------|:----------------------------------|
|         25 |             50 | False                                | False                             | False                             |
|         50 |            100 | False                                | False                             | False                             |
|        100 |            200 | True                                 | False                             | False                             |
|        150 |            300 | True                                 | True                              | False                             |
|        200 |            400 | True                                 | True                              | True                              |
|        300 |            600 | True                                 | True                              | True                              |

## L3

| scenario                                         |   elapsed_s |   mean_confidence |
|:-------------------------------------------------|------------:|------------------:|
| 1 Byzantine supports (conf 0.3), 9 honest reject |        0.01 |            0.0345 |
| 1 Byzantine supports (conf 0.3), 9 honest reject |        0.05 |            0.5178 |
| 1 Byzantine supports (conf 0.3), 9 honest reject |        0.1  |            0.8991 |
| 1 Byzantine supports (conf 0.3), 9 honest reject |        0.2  |            0.9977 |
| 1 Byzantine supports (conf 0.3), 9 honest reject |        0.5  |            0.999  |
| 1 Byzantine supports (conf 0.3), 9 honest reject |        1    |            0.999  |
| 0 supporters, 10 honest reject                   |        0.01 |            0      |
| 0 supporters, 10 honest reject                   |        0.05 |            0      |
| 0 supporters, 10 honest reject                   |        0.1  |            0      |
| 0 supporters, 10 honest reject                   |        0.2  |            0      |
| 0 supporters, 10 honest reject                   |        0.5  |            0      |
| 0 supporters, 10 honest reject                   |        1    |            0      |
| 10 honest support (conf 0.9)                     |        0.01 |            0.6572 |
| 10 honest support (conf 0.9)                     |        0.05 |            0.999  |
| 10 honest support (conf 0.9)                     |        0.1  |            0.999  |
| 10 honest support (conf 0.9)                     |        0.2  |            0.999  |
| 10 honest support (conf 0.9)                     |        0.5  |            0.999  |
| 10 honest support (conf 0.9)                     |        1    |            0.999  |

## L4

|   byzantine_of_10 |   max_honest_dev_rad |   as_fraction_of_cycle |
|------------------:|---------------------:|-----------------------:|
|                 0 |                0.025 |                  0.004 |
|                 1 |                0.027 |                  0.004 |
|                 2 |                0.028 |                  0.005 |
|                 3 |                0.032 |                  0.005 |
|                 4 |                0.035 |                  0.006 |

## L5

|   adjacent_swap_prob |   distinct_hashes_of_20 |
|---------------------:|------------------------:|
|                0     |                       1 |
|                0.001 |                       3 |
|                0.01  |                      15 |
|                0.1   |                      20 |
|                1     |                      20 |

