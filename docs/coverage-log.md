# Lord-of-the-Mods
# coverage-log


## 0.12.1 - 2027-01-01

```text
=============================== tests coverage ================================
______________ coverage: platform win32, python 3.12.10-final-0 _______________

Name                                     Stmts   Miss  Cover   Missing
----------------------------------------------------------------------
src\lotm\__init__.py                         9      0   100%
src\lotm\__main__.py                         2      0   100%
src\lotm\_io.py                             72      0   100%
src\lotm\big\__init__.py                    25      0   100%
src\lotm\big\__main__.py                     2      0   100%
src\lotm\big\_paths.py                      21      0   100%
src\lotm\big\cli.py                        111      0   100%
src\lotm\big\differ.py                      55      0   100%
src\lotm\big\overlay.py                     24      0   100%
src\lotm\big\packer.py                      38      0   100%
src\lotm\big\unpacker.py                    51      0   100%
src\lotm\cli.py                             38      0   100%
src\lotm\game_ui\__init__.py                15      0   100%
src\lotm\game_ui\apt.py                    166      0   100%
src\lotm\hash\__init__.py                   15      0   100%
src\lotm\ini\__init__.py                    43      0   100%
src\lotm\ini\cli.py                        223      0   100%
src\lotm\ini\diagnostics.py                 90      0   100%
src\lotm\ini\formatter.py                   49      0   100%
src\lotm\ini\parser.py                      28      0   100%
src\lotm\lua\__init__.py                    47      0   100%
src\lotm\lua\cli.py                        208      0   100%
src\lotm\lua\diagnostics.py                 60      0   100%
src\lotm\lua\formatter.py                   48      0   100%
src\lotm\lua\parser.py                      34      0   100%
src\lotm\lua\refactor.py                     9      0   100%
src\lotm\map\__init__.py                    61      0   100%
src\lotm\map\builder.py                     18      0   100%
src\lotm\map\cli.py                        238      0   100%
src\lotm\map\diagnostics.py                144      0   100%
src\lotm\map\exporter.py                   157      0   100%
src\lotm\map\parser.py                      68      0   100%
src\lotm\modstack\__init__.py                6      0   100%
src\lotm\modstack\authoring.py             414      0   100%
src\lotm\modstack\cli.py                   645      0   100%
src\lotm\modstack\database.py              121      0   100%
src\lotm\modstack\devmode.py               314      0   100%
src\lotm\modstack\engine.py                186      0   100%
src\lotm\modstack\exceptions.py             78      0   100%
src\lotm\modstack\filesystem.py            503      0   100%
src\lotm\modstack\models.py                314      0   100%
src\lotm\modstack\paths.py                 177      0   100%
src\lotm\modstack\planning.py              272      0   100%
src\lotm\modstack\recovery.py              528      0   100%
src\lotm\modstack\reload.py                496      0   100%
src\lotm\modstack\revisions.py             254      0   100%
src\lotm\modstack\snapshots.py             245      0   100%
src\lotm\modstack\store_ops.py             243      0   100%
src\lotm\modstack\transactions.py          421      0   100%
src\lotm\pipeline\__init__.py                5      0   100%
src\lotm\pipeline\editor.py                629      0   100%
src\lotm\pipeline\openers.py                44      0   100%
src\lotm\pipeline\stages.py                159      0   100%
src\lotm\strings\__init__.py                31      0   100%
src\lotm\strings\cli.py                    181      0   100%
src\lotm\strings\diagnostics.py             48      0   100%
src\lotm\strings\formatter.py               34      0   100%
src\lotm\strings\parser.py                  24      0   100%
src\lotm\workspace\__init__.py               9      0   100%
src\lotm\workspace\diagnostic_types.py     158      0   100%
src\lotm\workspace\diagnostics.py          470      0   100%
src\lotm\workspace\duplicates.py            98      0   100%
src\lotm\workspace\index.py                559      0   100%
src\lotm\workspace\load_order.py           150      0   100%
src\lotm\workspace\preprocessor.py         467      0   100%
src\lotm\workspace\sources.py              447      0   100%
src\lotm\workspace\tracer.py               333      0   100%
----------------------------------------------------------------------
TOTAL                                    11232      0   100%
```

```text
Cpp coverage at 95%.
Name                                  Total lines    Coverage    Missing
-------------------------------------------------------------------------
build\tests\lotm_core_tests.exe              1125         92%
build\tests\lotm_map_tests.exe               4032         93%
build\tests\lotm_big_tests.exe               2159         95%
build\tests\lotm_lua_tests.exe               2974         96%
build\tests\lotm_ini_tests.exe               5525         97%
build\tests\lotm_strings_tests.exe           1778         97%
src\ini\parser_utils.hpp                       44         61%    75-84, 117-119, 122-125
src\core\hash.cpp                             191         70%    65, 105-106, 119, 122, 127-129, 131-132, 134-135, 137, 139, 148-151, 158-164, 166-171, 173-174, 177-178, 180, 182-184, 186-187, 189-190, 192-198, 207, 214, 274, 285-286, 325-326
src\big\big_staging.cpp                       347         88%    90, 102, 107, 136, 165, 216, 226, 314, 363, 389, 404, 428, 440-445, 470-472, 478-480, 530-531, 534, 541, 550-551, 563-565, 569, 581-582, 597-598, 617-619, 621-622
src\core\mmap_file.cpp                         52         88%    43-44, 62-63, 75-76
src\map\references.cpp                        497         89%    46, 77, 111, 116, 167, 183, 207, 210, 215, 220, 269, 276, 281, 285, 298, 303, 309, 314, 317, 329, 336, 339, 352, 358, 387, 393, 397, 409, 412, 446, 487, 498, 508, 526, 532, 539, 544, 554, 577, 594, 600, 612, 616, 630, 635, 640, 678, 744, 820, 823-826
include\lua\options.hpp                        10         90%    85
src\map\chunk.cpp                             284         90%    39, 54, 101, 109, 112, 115, 146, 149, 158, 162, 191, 194-197, 233, 253, 263, 386, 401, 414-417, 436, 450, 473
include\ini\diagnostics.hpp                    12         92%    46
src\map\scripts.cpp                           626         92%    42, 57, 73, 116, 129, 151, 171, 177, 185, 232, 253, 265, 287, 299, 332, 337, 344, 353, 366, 405, 423, 440, 482, 503, 585, 656, 674, 734, 818, 827-829, 831-835, 968-969, 973, 975-978, 991, 993-994, 1014-1019
src\map\world.cpp                             969         92%    58, 116, 176, 192-194, 196-200, 225, 232, 420, 450-455, 484, 500, 506, 542, 579, 598, 638, 654, 659, 693, 707, 711, 715, 724, 734, 845, 880, 925-930, 958, 988, 1088-1091, 1154-1157, 1159-1162, 1184-1187, 1194-1197, 1219-1220, 1243, 1275, 1286-1287, 1320-1321, 1340-1341
include\lua\dialect.hpp                        42         95%    143, 151
src\ini\diagnostics.cpp                       226         95%    425, 467, 484-486, 494, 511, 513, 526, 529-530
src\ini\include_resolver.cpp                   38         95%    66, 92
src\lua\parser.cpp                            658         95%    95-96, 104-105, 134, 136, 138, 142, 144, 226, 510, 597, 626, 666, 681, 735, 763, 779, 855, 866, 888, 929, 1123-1124, 1236, 1280, 1344, 1347, 1361, 1398
src\map\dict.cpp                              264         95%    198, 211, 218, 221, 321, 339, 366-367, 370, 383, 387-388, 417
include\core\string_utils.hpp                  80         96%    102, 138-139
src\big\big_diff.cpp                          436         96%    71-72, 121-123, 143, 316, 457, 471, 482, 498, 514, 707-708, 710-711
src\ini\file_io.cpp                            24         96%    56
src\lua\formatter.cpp                         381         96%    47, 68, 109, 155, 164, 223, 336-337, 424, 467, 476, 500, 514, 525, 527, 547, 580
src\lua\linter.cpp                            378         96%    100, 107, 125, 160, 172-173, 228, 320, 355, 369, 528-529, 539-541, 616-617
include\core\encoding.hpp                      58         97%    80-81
src\big\big_archive.cpp                       354         97%    79, 109, 131, 151, 330, 335, 402, 411, 418, 439, 454
src\big\big_packer.cpp                        300         97%    106, 194, 235-236, 253, 264, 404, 459
src\big\big_writer.cpp                        159         97%    241, 290, 297, 303
src\core\encoding.cpp                         427         97%    104, 114, 128, 275, 285, 289, 298, 306, 316, 326, 709-710
src\lua\lexer.cpp                             463         97%    258-260, 524-528, 541-542, 875, 891, 955
src\strings\str_parser.cpp                    216         97%    113, 266, 401, 404, 418, 443
include\core\text_utils.hpp                   176         98%    172, 232, 243
include\ini\delimiter_group.hpp               359         98%    462, 466, 586, 611, 677, 682
include\ini\schema_rules.hpp                  361         98%    62-63, 87-88, 132, 429, 495, 538, 709
include\strings\str_ast.hpp                    54         98%    53
src\lua\refactor.cpp                          110         98%    76, 135
src\map\refpack.cpp                           252         98%    90, 267, 288, 417, 433
src\map\terrain.cpp                           432         98%    45, 113, 155, 208, 315, 594, 598, 637
include\core\path_utils.hpp                    94         99%    158
include\ini\ast.hpp                           219         99%    104, 177-178
src\big\big_overlay.cpp                       312         99%    363, 404, 407-408
src\ini\ast.cpp                               534         99%    70, 90, 178, 199
src\ini\ini_parser.cpp                        430         99%    52, 96, 128, 757
src\strings\str_ast.cpp                       341         99%    37-38
include\big\big_archive.hpp                    17        100%
include\big\big_diff.hpp                        9        100%
include\big\big_overlay.hpp                     8        100%
include\big\big_packer.hpp                     17        100%
include\core\endian.hpp                        21        100%
include\core\exceptions.hpp                     4        100%
include\core\mmap_file.hpp                      9        100%
include\core\sage_limits.hpp                   12        100%
include\core\stable_vector.hpp                177        100%
include\ini\lexer.hpp                          94        100%
include\ini\parser.hpp                         64        100%
include\ini\schema.hpp                          7        100%
include\lua\ast.hpp                            10        100%
include\lua\lexer.hpp                          12        100%
include\lua\sage_api.hpp                       10        100%
include\map\chunk.hpp                          11        100%
include\map\limits.hpp                          7        100%
include\map\scripts.hpp                         3        100%
include\map\world.hpp                          22        100%
src\big\big_staging.hpp                         5        100%
src\ini\repair.cpp                             61        100%
src\ini\serializer.cpp                        348        100%    232
src\ini\validation_rules.hpp                   49        100%
src\strings\str_serializer.cpp                 78        100%
-------------------------------------------------------------------------
TOTAL                                       12265         95%

Remaining 5% C++ consists of unmockable OS/hardware I/O faults (e.g., sudden disk space exhaustion during `out_file.write()`, physical read truncations) which are exempt from unit testing.
```


## 0.12.0 - 2026-12-31

```text
=============================== tests coverage ================================
______________ coverage: platform win32, python 3.12.10-final-0 _______________

Name                                     Stmts   Miss  Cover   Missing
----------------------------------------------------------------------
src\lotm\__init__.py                         9      0   100%
src\lotm\__main__.py                         2      0   100%
src\lotm\_io.py                             72      0   100%
src\lotm\big\__init__.py                    25      0   100%
src\lotm\big\__main__.py                     2      0   100%
src\lotm\big\_paths.py                      21      0   100%
src\lotm\big\cli.py                        111      0   100%
src\lotm\big\differ.py                      55      0   100%
src\lotm\big\overlay.py                     24      0   100%
src\lotm\big\packer.py                      38      0   100%
src\lotm\big\unpacker.py                    51      0   100%
src\lotm\cli.py                             38      0   100%
src\lotm\game_ui\__init__.py                15      0   100%
src\lotm\game_ui\apt.py                    166      0   100%
src\lotm\hash\__init__.py                   15      0   100%
src\lotm\ini\__init__.py                    43      0   100%
src\lotm\ini\cli.py                        223      0   100%
src\lotm\ini\diagnostics.py                 90      0   100%
src\lotm\ini\formatter.py                   49      0   100%
src\lotm\ini\parser.py                      28      0   100%
src\lotm\lua\__init__.py                    47      0   100%
src\lotm\lua\cli.py                        208      0   100%
src\lotm\lua\diagnostics.py                 60      0   100%
src\lotm\lua\formatter.py                   48      0   100%
src\lotm\lua\parser.py                      34      0   100%
src\lotm\lua\refactor.py                     9      0   100%
src\lotm\map\__init__.py                    61      0   100%
src\lotm\map\builder.py                     18      0   100%
src\lotm\map\cli.py                        238      0   100%
src\lotm\map\diagnostics.py                144      0   100%
src\lotm\map\exporter.py                   157      0   100%
src\lotm\map\parser.py                      68      0   100%
src\lotm\modstack\__init__.py                6      0   100%
src\lotm\modstack\authoring.py             414      0   100%
src\lotm\modstack\cli.py                   645      0   100%
src\lotm\modstack\database.py              117      0   100%
src\lotm\modstack\devmode.py               314      0   100%
src\lotm\modstack\engine.py                186      0   100%
src\lotm\modstack\exceptions.py             78      0   100%
src\lotm\modstack\filesystem.py            503      0   100%
src\lotm\modstack\models.py                314      0   100%
src\lotm\modstack\paths.py                 177      0   100%
src\lotm\modstack\planning.py              272      0   100%
src\lotm\modstack\recovery.py              528      0   100%
src\lotm\modstack\reload.py                496      0   100%
src\lotm\modstack\revisions.py             254      0   100%
src\lotm\modstack\snapshots.py             245      0   100%
src\lotm\modstack\store_ops.py             243      0   100%
src\lotm\modstack\transactions.py          421      0   100%
src\lotm\pipeline\__init__.py                5      0   100%
src\lotm\pipeline\editor.py                629      0   100%
src\lotm\pipeline\openers.py                44      0   100%
src\lotm\pipeline\stages.py                159      0   100%
src\lotm\strings\__init__.py                31      0   100%
src\lotm\strings\cli.py                    181      0   100%
src\lotm\strings\diagnostics.py             48      0   100%
src\lotm\strings\formatter.py               34      0   100%
src\lotm\strings\parser.py                  24      0   100%
src\lotm\workspace\__init__.py               9      0   100%
src\lotm\workspace\diagnostic_types.py     158      0   100%
src\lotm\workspace\diagnostics.py          470      0   100%
src\lotm\workspace\duplicates.py            98      0   100%
src\lotm\workspace\index.py                559      0   100%
src\lotm\workspace\load_order.py           150      0   100%
src\lotm\workspace\preprocessor.py         467      0   100%
src\lotm\workspace\sources.py              447      0   100%
src\lotm\workspace\tracer.py               333      0   100%
----------------------------------------------------------------------
TOTAL                                    11228      0   100%
```

```text
Cpp coverage at 95%.
Name                                  Total lines    Coverage    Missing
-------------------------------------------------------------------------
build\tests\lotm_core_tests.exe              1125         92%
build\tests\lotm_map_tests.exe               4032         93%
build\tests\lotm_big_tests.exe               2159         95%
build\tests\lotm_lua_tests.exe               2974         96%
build\tests\lotm_ini_tests.exe               5525         97%
build\tests\lotm_strings_tests.exe           1778         97%
src\ini\parser_utils.hpp                       44         61%    75-84, 117-119, 122-125
src\core\hash.cpp                             191         70%    65, 105-106, 119, 122, 127-129, 131-132, 134-135, 137, 139, 148-151, 158-164, 166-171, 173-174, 177-178, 180, 182-184, 186-187, 189-190, 192-198, 207, 214, 274, 285-286, 325-326
src\big\big_staging.cpp                       347         88%    90, 102, 107, 136, 165, 216, 226, 314, 363, 389, 404, 428, 440-445, 470-472, 478-480, 530-531, 534, 541, 550-551, 563-565, 569, 581-582, 597-598, 617-619, 621-622
src\core\mmap_file.cpp                         52         88%    43-44, 62-63, 75-76
src\map\references.cpp                        497         89%    46, 77, 111, 116, 167, 183, 207, 210, 215, 220, 269, 276, 281, 285, 298, 303, 309, 314, 317, 329, 336, 339, 352, 358, 387, 393, 397, 409, 412, 446, 487, 498, 508, 526, 532, 539, 544, 554, 577, 594, 600, 612, 616, 630, 635, 640, 678, 744, 820, 823-826
include\lua\options.hpp                        10         90%    85
src\map\chunk.cpp                             284         90%    39, 54, 101, 109, 112, 115, 146, 149, 158, 162, 191, 194-197, 233, 253, 263, 386, 401, 414-417, 436, 450, 473
include\ini\diagnostics.hpp                    12         92%    46
src\map\scripts.cpp                           626         92%    42, 57, 73, 116, 129, 151, 171, 177, 185, 232, 253, 265, 287, 299, 332, 337, 344, 353, 366, 405, 423, 440, 482, 503, 585, 656, 674, 734, 818, 827-829, 831-835, 968-969, 973, 975-978, 991, 993-994, 1014-1019
src\map\world.cpp                             969         92%    58, 116, 176, 192-194, 196-200, 225, 232, 420, 450-455, 484, 500, 506, 542, 579, 598, 638, 654, 659, 693, 707, 711, 715, 724, 734, 845, 880, 925-930, 958, 988, 1088-1091, 1154-1157, 1159-1162, 1184-1187, 1194-1197, 1219-1220, 1243, 1275, 1286-1287, 1320-1321, 1340-1341
include\lua\dialect.hpp                        42         95%    143, 151
src\ini\diagnostics.cpp                       226         95%    425, 467, 484-486, 494, 511, 513, 526, 529-530
src\ini\include_resolver.cpp                   38         95%    66, 92
src\lua\parser.cpp                            658         95%    95-96, 104-105, 134, 136, 138, 142, 144, 226, 510, 597, 626, 666, 681, 735, 763, 779, 855, 866, 888, 929, 1123-1124, 1236, 1280, 1344, 1347, 1361, 1398
src\map\dict.cpp                              264         95%    198, 211, 218, 221, 321, 339, 366-367, 370, 383, 387-388, 417
include\core\string_utils.hpp                  80         96%    102, 138-139
src\big\big_diff.cpp                          436         96%    71-72, 121-123, 143, 316, 457, 471, 482, 498, 514, 707-708, 710-711
src\ini\file_io.cpp                            24         96%    56
src\lua\formatter.cpp                         381         96%    47, 68, 109, 155, 164, 223, 336-337, 424, 467, 476, 500, 514, 525, 527, 547, 580
src\lua\linter.cpp                            378         96%    100, 107, 125, 160, 172-173, 228, 320, 355, 369, 528-529, 539-541, 616-617
include\core\encoding.hpp                      58         97%    80-81
src\big\big_archive.cpp                       354         97%    79, 109, 131, 151, 330, 335, 402, 411, 418, 439, 454
src\big\big_packer.cpp                        300         97%    106, 194, 235-236, 253, 264, 404, 459
src\big\big_writer.cpp                        159         97%    241, 290, 297, 303
src\core\encoding.cpp                         427         97%    104, 114, 128, 275, 285, 289, 298, 306, 316, 326, 709-710
src\lua\lexer.cpp                             463         97%    258-260, 524-528, 541-542, 875, 891, 955
src\strings\str_parser.cpp                    216         97%    113, 266, 401, 404, 418, 443
include\core\text_utils.hpp                   176         98%    172, 232, 243
include\ini\delimiter_group.hpp               359         98%    462, 466, 586, 611, 677, 682
include\ini\schema_rules.hpp                  361         98%    62-63, 87-88, 132, 429, 495, 538, 709
include\strings\str_ast.hpp                    54         98%    53
src\lua\refactor.cpp                          110         98%    76, 135
src\map\refpack.cpp                           252         98%    90, 267, 288, 417, 433
src\map\terrain.cpp                           432         98%    45, 113, 155, 208, 315, 594, 598, 637
include\core\path_utils.hpp                    94         99%    158
include\ini\ast.hpp                           219         99%    104, 177-178
src\big\big_overlay.cpp                       312         99%    363, 404, 407-408
src\ini\ast.cpp                               534         99%    70, 90, 178, 199
src\ini\ini_parser.cpp                        430         99%    52, 96, 128, 757
src\strings\str_ast.cpp                       341         99%    37-38
include\big\big_archive.hpp                    17        100%
include\big\big_diff.hpp                        9        100%
include\big\big_overlay.hpp                     8        100%
include\big\big_packer.hpp                     17        100%
include\core\endian.hpp                        21        100%
include\core\exceptions.hpp                     4        100%
include\core\mmap_file.hpp                      9        100%
include\core\sage_limits.hpp                   12        100%
include\core\stable_vector.hpp                177        100%
include\ini\lexer.hpp                          94        100%
include\ini\parser.hpp                         64        100%
include\ini\schema.hpp                          7        100%
include\lua\ast.hpp                            10        100%
include\lua\lexer.hpp                          12        100%
include\lua\sage_api.hpp                       10        100%
include\map\chunk.hpp                          11        100%
include\map\limits.hpp                          7        100%
include\map\scripts.hpp                         3        100%
include\map\world.hpp                          22        100%
src\big\big_staging.hpp                         5        100%
src\ini\repair.cpp                             61        100%
src\ini\serializer.cpp                        348        100%    232
src\ini\validation_rules.hpp                   49        100%
src\strings\str_serializer.cpp                 78        100%
-------------------------------------------------------------------------
TOTAL                                       12265         95%

Remaining 5% C++ consists of unmockable OS/hardware I/O faults (e.g., sudden disk space exhaustion during `out_file.write()`, physical read truncations) which are exempt from unit testing.
```


## 0.11.0 - 2026-12-25

```text
=============================== tests coverage ================================
______________ coverage: platform win32, python 3.12.10-final-0 _______________

Name                                     Stmts   Miss  Cover   Missing
----------------------------------------------------------------------
src\lotm\__init__.py                         9      0   100%
src\lotm\__main__.py                         2      0   100%
src\lotm\_io.py                             72      0   100%
src\lotm\big\__init__.py                    25      0   100%
src\lotm\big\__main__.py                     2      0   100%
src\lotm\big\_paths.py                      21      0   100%
src\lotm\big\cli.py                        111      0   100%
src\lotm\big\differ.py                      55      0   100%
src\lotm\big\overlay.py                     24      0   100%
src\lotm\big\packer.py                      38      0   100%
src\lotm\big\unpacker.py                    51      0   100%
src\lotm\cli.py                             36      0   100%
src\lotm\game_ui\__init__.py                15      0   100%
src\lotm\game_ui\apt.py                    166      0   100%
src\lotm\ini\__init__.py                    43      0   100%
src\lotm\ini\cli.py                        223      0   100%
src\lotm\ini\diagnostics.py                 90      0   100%
src\lotm\ini\formatter.py                   49      0   100%
src\lotm\ini\parser.py                      28      0   100%
src\lotm\lua\__init__.py                    47      0   100%
src\lotm\lua\cli.py                        208      0   100%
src\lotm\lua\diagnostics.py                 60      0   100%
src\lotm\lua\formatter.py                   48      0   100%
src\lotm\lua\parser.py                      34      0   100%
src\lotm\lua\refactor.py                     9      0   100%
src\lotm\map\__init__.py                    61      0   100%
src\lotm\map\builder.py                     18      0   100%
src\lotm\map\cli.py                        238      0   100%
src\lotm\map\diagnostics.py                144      0   100%
src\lotm\map\exporter.py                   157      0   100%
src\lotm\map\parser.py                      68      0   100%
src\lotm\pipeline\__init__.py                5      0   100%
src\lotm\pipeline\editor.py                629      0   100%
src\lotm\pipeline\openers.py                44      0   100%
src\lotm\pipeline\stages.py                159      0   100%
src\lotm\strings\__init__.py                31      0   100%
src\lotm\strings\cli.py                    181      0   100%
src\lotm\strings\diagnostics.py             48      0   100%
src\lotm\strings\formatter.py               34      0   100%
src\lotm\strings\parser.py                  24      0   100%
src\lotm\workspace\__init__.py               9      0   100%
src\lotm\workspace\diagnostic_types.py     158      0   100%
src\lotm\workspace\diagnostics.py          470      0   100%
src\lotm\workspace\duplicates.py            98      0   100%
src\lotm\workspace\index.py                559      0   100%
src\lotm\workspace\load_order.py           150      0   100%
src\lotm\workspace\preprocessor.py         467      0   100%
src\lotm\workspace\sources.py              447      0   100%
src\lotm\workspace\tracer.py               333      0   100%
----------------------------------------------------------------------
TOTAL                                     5998      0   100%
```

```text
Cpp coverage at 96%.
Name                                  Total lines    Coverage    Missing
-------------------------------------------------------------------------
build\tests\lotm_map_tests.exe               4028         93%
build\tests\lotm_big_tests.exe               2894         96%
build\tests\lotm_lua_tests.exe               2970         96%
build\tests\lotm_ini_tests.exe               5521         97%
build\tests\lotm_strings_tests.exe           1774         97%
src\ini\parser_utils.hpp                       44         61%    75-84, 117-119, 122-125
src\big\big_staging.cpp                       347         88%    90, 102, 107, 136, 165, 216, 226, 314, 363, 389, 404, 428, 440-445, 470-472, 478-480, 530-531, 534, 541, 550-551, 563-565, 569, 581-582, 597-598, 617-619, 621-622
src\core\mmap_file.cpp                         52         88%    43-44, 62-63, 75-76
src\map\references.cpp                        497         89%    46, 77, 111, 116, 167, 183, 207, 210, 215, 220, 269, 276, 281, 285, 298, 303, 309, 314, 317, 329, 336, 339, 352, 358, 387, 393, 397, 409, 412, 446, 487, 498, 508, 526, 532, 539, 544, 554, 577, 594, 600, 612, 616, 630, 635, 640, 678, 744, 820, 823-826
include\lua\options.hpp                        10         90%    85
src\map\chunk.cpp                             284         90%    39, 54, 101, 109, 112, 115, 146, 149, 158, 162, 191, 194-197, 233, 253, 263, 386, 401, 414-417, 436, 450, 473
include\ini\diagnostics.hpp                    12         92%    46
src\map\scripts.cpp                           626         92%    42, 57, 73, 116, 129, 151, 171, 177, 185, 232, 253, 265, 287, 299, 332, 337, 344, 353, 366, 405, 423, 440, 482, 503, 585, 656, 674, 734, 818, 827-829, 831-835, 968-969, 973, 975-978, 991, 993-994, 1014-1019
src\map\world.cpp                             969         92%    58, 116, 176, 192-194, 196-200, 225, 232, 420, 450-455, 484, 500, 506, 542, 579, 598, 638, 654, 659, 693, 707, 711, 715, 724, 734, 845, 880, 925-930, 958, 988, 1088-1091, 1154-1157, 1159-1162, 1184-1187, 1194-1197, 1219-1220, 1243, 1275, 1286-1287, 1320-1321, 1340-1341
include\lua\dialect.hpp                        42         95%    143, 151
src\ini\diagnostics.cpp                       226         95%    425, 467, 484-486, 494, 511, 513, 526, 529-530
src\ini\include_resolver.cpp                   38         95%    66, 92
src\lua\parser.cpp                            658         95%    95-96, 104-105, 134, 136, 138, 142, 144, 226, 510, 597, 626, 666, 681, 735, 763, 779, 855, 866, 888, 929, 1123-1124, 1236, 1280, 1344, 1347, 1361, 1398
src\map\dict.cpp                              264         95%    198, 211, 218, 221, 321, 339, 366-367, 370, 383, 387-388, 417
include\core\string_utils.hpp                  80         96%    102, 138-139
src\big\big_diff.cpp                          436         96%    71-72, 121-123, 143, 316, 457, 471, 482, 498, 514, 707-708, 710-711
src\ini\file_io.cpp                            24         96%    56
src\lua\formatter.cpp                         381         96%    47, 68, 109, 155, 164, 223, 336-337, 424, 467, 476, 500, 514, 525, 527, 547, 580
src\lua\linter.cpp                            378         96%    100, 107, 125, 160, 172-173, 228, 320, 355, 369, 528-529, 539-541, 616-617
include\core\encoding.hpp                      58         97%    80-81
src\big\big_archive.cpp                       354         97%    79, 109, 131, 151, 330, 335, 402, 411, 418, 439, 454
src\big\big_packer.cpp                        300         97%    106, 194, 235-236, 253, 264, 404, 459
src\big\big_writer.cpp                        159         97%    241, 290, 297, 303
src\core\encoding.cpp                         427         97%    104, 114, 128, 275, 285, 289, 298, 306, 316, 326, 709-710
src\lua\lexer.cpp                             463         97%    258-260, 524-528, 541-542, 875, 891, 955
src\strings\str_parser.cpp                    216         97%    113, 266, 401, 404, 418, 443
include\core\text_utils.hpp                   176         98%    172, 232, 243
include\ini\delimiter_group.hpp               359         98%    462, 466, 586, 611, 677, 682
include\ini\schema_rules.hpp                  361         98%    62-63, 87-88, 132, 429, 495, 538, 709
include\strings\str_ast.hpp                    54         98%    53
src\lua\refactor.cpp                          110         98%    76, 135
src\map\refpack.cpp                           252         98%    90, 267, 288, 417, 433
src\map\terrain.cpp                           432         98%    45, 113, 155, 208, 315, 594, 598, 637
include\core\path_utils.hpp                    94         99%    158
include\ini\ast.hpp                           219         99%    104, 177-178
src\big\big_overlay.cpp                       312         99%    363, 404, 407-408
src\ini\ast.cpp                               534         99%    70, 90, 178, 199
src\ini\ini_parser.cpp                        430         99%    52, 96, 128, 757
src\strings\str_ast.cpp                       341         99%    37-38
include\big\big_archive.hpp                    17        100%
include\big\big_diff.hpp                        9        100%
include\big\big_overlay.hpp                     8        100%
include\big\big_packer.hpp                     17        100%
include\core\endian.hpp                        21        100%
include\core\mmap_file.hpp                      9        100%
include\core\sage_limits.hpp                   12        100%
include\core\stable_vector.hpp                177        100%
include\ini\lexer.hpp                          94        100%
include\ini\parser.hpp                         64        100%
include\ini\schema.hpp                          7        100%
include\lua\ast.hpp                            10        100%
include\lua\lexer.hpp                          12        100%
include\lua\sage_api.hpp                       10        100%
include\map\chunk.hpp                          11        100%
include\map\limits.hpp                          7        100%
include\map\scripts.hpp                         3        100%
include\map\world.hpp                          22        100%
src\big\big_staging.hpp                         5        100%
src\ini\repair.cpp                             61        100%
src\ini\serializer.cpp                        348        100%    232
src\ini\validation_rules.hpp                   49        100%
src\strings\str_serializer.cpp                 78        100%
-------------------------------------------------------------------------
TOTAL                                       12070         96%

Remaining 4% C++ consists of unmockable OS/hardware I/O faults (e.g., sudden disk space exhaustion during `out_file.write()`, physical read truncations) which are exempt from unit testing.
```


## 0.10.0 - 2026-12-20

```text
=============================== tests coverage ================================
______________ coverage: platform win32, python 3.12.10-final-0 _______________

Name                                     Stmts   Miss  Cover   Missing
----------------------------------------------------------------------
src\lotm\__init__.py                         9      0   100%
src\lotm\__main__.py                         2      0   100%
src\lotm\_io.py                             72      0   100%
src\lotm\big\__init__.py                    25      0   100%
src\lotm\big\__main__.py                     2      0   100%
src\lotm\big\_paths.py                      21      0   100%
src\lotm\big\cli.py                        111      0   100%
src\lotm\big\differ.py                      55      0   100%
src\lotm\big\overlay.py                     24      0   100%
src\lotm\big\packer.py                      38      0   100%
src\lotm\big\unpacker.py                    51      0   100%
src\lotm\cli.py                             34      0   100%
src\lotm\game_ui\__init__.py                15      0   100%
src\lotm\game_ui\apt.py                    166      0   100%
src\lotm\ini\__init__.py                    43      0   100%
src\lotm\ini\cli.py                        223      0   100%
src\lotm\ini\diagnostics.py                 90      0   100%
src\lotm\ini\formatter.py                   49      0   100%
src\lotm\ini\parser.py                      28      0   100%
src\lotm\lua\__init__.py                    47      0   100%
src\lotm\lua\cli.py                        208      0   100%
src\lotm\lua\diagnostics.py                 60      0   100%
src\lotm\lua\formatter.py                   48      0   100%
src\lotm\lua\parser.py                      34      0   100%
src\lotm\lua\refactor.py                     9      0   100%
src\lotm\pipeline\__init__.py                5      0   100%
src\lotm\pipeline\editor.py                553      0   100%
src\lotm\pipeline\openers.py                32      0   100%
src\lotm\pipeline\stages.py                142      0   100%
src\lotm\strings\__init__.py                31      0   100%
src\lotm\strings\cli.py                    181      0   100%
src\lotm\strings\diagnostics.py             48      0   100%
src\lotm\strings\formatter.py               34      0   100%
src\lotm\strings\parser.py                  24      0   100%
src\lotm\workspace\__init__.py               9      0   100%
src\lotm\workspace\diagnostic_types.py     158      0   100%
src\lotm\workspace\diagnostics.py          464      0   100%
src\lotm\workspace\duplicates.py            98      0   100%
src\lotm\workspace\index.py                497      0   100%
src\lotm\workspace\load_order.py           150      0   100%
src\lotm\workspace\preprocessor.py         467      0   100%
src\lotm\workspace\sources.py              400      0   100%
src\lotm\workspace\tracer.py               322      0   100%
----------------------------------------------------------------------
TOTAL                                     5062      0   100%
```

```text
Cpp coverage at 97%.
Name                                  Total lines    Coverage    Missing
-------------------------------------------------------------------------
build\tests\lotm_big_tests.exe               2894         96%
build\tests\lotm_lua_tests.exe               2970         96%
build\tests\lotm_ini_tests.exe               5521         97%
build\tests\lotm_strings_tests.exe           1774         97%
src\ini\parser_utils.hpp                       44         61%    75-84, 117-119, 122-125
src\big\big_staging.cpp                       347         88%    90, 102, 107, 136, 165, 216, 226, 314, 363, 389, 404, 428, 440-445, 470-472, 478-480, 530-531, 534, 541, 550-551, 563-565, 569, 581-582, 597-598, 617-619, 621-622
src\core\mmap_file.cpp                         52         88%    43-44, 62-63, 75-76
include\lua\options.hpp                        10         90%    85
include\ini\diagnostics.hpp                    12         92%    46
include\lua\dialect.hpp                        42         95%    143, 151
src\ini\diagnostics.cpp                       226         95%    425, 467, 484-486, 494, 511, 513, 526, 529-530
src\ini\include_resolver.cpp                   38         95%    66, 92
src\lua\parser.cpp                            658         95%    95-96, 104-105, 134, 136, 138, 142, 144, 226, 510, 597, 626, 666, 681, 735, 763, 779, 855, 866, 888, 929, 1123-1124, 1236, 1280, 1344, 1347, 1361, 1398
include\core\string_utils.hpp                  80         96%    102, 138-139
src\big\big_diff.cpp                          436         96%    71-72, 121-123, 143, 316, 457, 471, 482, 498, 514, 707-708, 710-711
src\ini\file_io.cpp                            24         96%    56
src\lua\formatter.cpp                         381         96%    47, 68, 109, 155, 164, 223, 336-337, 424, 467, 476, 500, 514, 525, 527, 547, 580
src\lua\linter.cpp                            378         96%    100, 107, 125, 160, 172-173, 228, 320, 355, 369, 528-529, 539-541, 616-617
include\core\encoding.hpp                      58         97%    80-81
src\big\big_archive.cpp                       354         97%    79, 109, 131, 151, 330, 335, 402, 411, 418, 439, 454
src\big\big_packer.cpp                        300         97%    106, 194, 235-236, 253, 264, 404, 459
src\big\big_writer.cpp                        159         97%    241, 290, 297, 303
src\core\encoding.cpp                         427         97%    104, 114, 128, 275, 285, 289, 298, 306, 316, 326, 709-710
src\lua\lexer.cpp                             463         97%    258-260, 524-528, 541-542, 875, 891, 955
src\strings\str_parser.cpp                    216         97%    113, 266, 401, 404, 418, 443
include\core\text_utils.hpp                   176         98%    172, 232, 243
include\ini\delimiter_group.hpp               359         98%    462, 466, 586, 611, 677, 682
include\ini\schema_rules.hpp                  361         98%    62-63, 87-88, 132, 429, 495, 538, 709
include\strings\str_ast.hpp                    54         98%    53
src\lua\refactor.cpp                          110         98%    76, 135
include\core\path_utils.hpp                    94         99%    158
include\ini\ast.hpp                           219         99%    104, 177-178
src\big\big_overlay.cpp                       312         99%    363, 404, 407-408
src\ini\ast.cpp                               534         99%    70, 90, 178, 199
src\ini\ini_parser.cpp                        430         99%    52, 96, 128, 757
src\strings\str_ast.cpp                       341         99%    37-38
include\big\big_archive.hpp                    17        100%
include\big\big_diff.hpp                        9        100%
include\big\big_overlay.hpp                     8        100%
include\big\big_packer.hpp                     17        100%
include\core\endian.hpp                        21        100%
include\core\mmap_file.hpp                      9        100%
include\core\sage_limits.hpp                   12        100%
include\core\stable_vector.hpp                177        100%
include\ini\lexer.hpp                          94        100%
include\ini\parser.hpp                         64        100%
include\ini\schema.hpp                          7        100%
include\lua\ast.hpp                            10        100%
include\lua\lexer.hpp                          12        100%
include\lua\sage_api.hpp                       10        100%
src\big\big_staging.hpp                         5        100%
src\ini\repair.cpp                             61        100%
src\ini\serializer.cpp                        348        100%    232
src\ini\validation_rules.hpp                   49        100%
src\strings\str_serializer.cpp                 78        100%
-------------------------------------------------------------------------
TOTAL                                        8703         97%

Remaining 3% C++ consists of unmockable OS/hardware I/O faults (e.g., sudden disk space exhaustion during `out_file.write()`, physical read truncations) which are exempt from unit testing.
```


## 0.9.0 - 2026-12-13

```text
=============================== tests coverage ================================
______________ coverage: platform win32, python 3.12.10-final-0 _______________

Name                                     Stmts   Miss  Cover   Missing
----------------------------------------------------------------------
src\lotm\__init__.py                         7      0   100%
src\lotm\__main__.py                         1      0   100%
src\lotm\_io.py                             57      0   100%
src\lotm\big\__init__.py                    25      0   100%
src\lotm\big\__main__.py                     1      0   100%
src\lotm\big\_paths.py                      21      0   100%
src\lotm\big\cli.py                        111      0   100%
src\lotm\big\differ.py                      55      0   100%
src\lotm\big\overlay.py                     24      0   100%
src\lotm\big\packer.py                      38      0   100%
src\lotm\big\unpacker.py                    51      0   100%
src\lotm\cli.py                             34      0   100%
src\lotm\ini\__init__.py                    40      0   100%
src\lotm\ini\cli.py                        217      0   100%
src\lotm\ini\diagnostics.py                 90      0   100%
src\lotm\ini\formatter.py                   49      0   100%
src\lotm\ini\parser.py                      27      0   100%
src\lotm\lua\__init__.py                    45      0   100%
src\lotm\lua\cli.py                        203      0   100%
src\lotm\lua\diagnostics.py                 60      0   100%
src\lotm\lua\formatter.py                   48      0   100%
src\lotm\lua\parser.py                      32      0   100%
src\lotm\lua\refactor.py                     9      0   100%
src\lotm\pipeline\__init__.py                4      0   100%
src\lotm\pipeline\editor.py                563      0   100%
src\lotm\pipeline\stages.py                142      0   100%
src\lotm\strings\__init__.py                27      0   100%
src\lotm\strings\cli.py                    156      0   100%
src\lotm\strings\diagnostics.py             48      0   100%
src\lotm\strings\formatter.py               34      0   100%
src\lotm\strings\parser.py                  23      0   100%
src\lotm\workspace\__init__.py               8      0   100%
src\lotm\workspace\diagnostic_types.py     150      0   100%
src\lotm\workspace\diagnostics.py          437      0   100%
src\lotm\workspace\duplicates.py            99      0   100%
src\lotm\workspace\index.py                268      0   100%
src\lotm\workspace\preprocessor.py         319      0   100%
src\lotm\workspace\sources.py              257      0   100%
src\lotm\workspace\tracer.py               259      0   100%
----------------------------------------------------------------------
TOTAL                                     4039      0   100%
```

```text
Cpp coverage at 97%.
Name                                  Total lines    Coverage    Missing
-------------------------------------------------------------------------
build\tests\lotm_big_tests.exe               2467         96%
build\tests\lotm_lua_tests.exe               2620         96%
build\tests\lotm_ini_tests.exe               4884         97%
build\tests\lotm_strings_tests.exe           1302         97%
src\ini\parser_utils.hpp                       36         47%    57-68, 95-97, 100-103
src\big\big_staging.cpp                       286         86%    82, 133, 143, 199, 211, 216, 243, 273, 285-290, 315-317, 323-325, 375-376, 379, 386, 395-396, 408-410, 414, 426-427, 442-443, 462-464, 466-467
src\core\mmap_file.cpp                         52         88%    43-44, 62-63, 75-76
include\lua\options.hpp                        10         90%    85
include\core\encoding.hpp                      54         91%    47-48, 78, 88, 102
include\ini\diagnostics.hpp                    12         92%    46
include\lua\dialect.hpp                        42         95%    143, 151
src\ini\include_resolver.cpp                   38         95%    66, 92
src\lua\formatter.cpp                         371         95%    47, 68, 109, 145, 155, 164, 223, 336-337, 424, 467, 476, 500, 514, 525, 527, 547, 580
src\lua\parser.cpp                            648         95%    95-96, 104-105, 134, 136, 138, 142, 144, 226, 510, 597, 626, 666, 681, 735, 763, 779, 855, 866, 888, 929, 1123-1124, 1233, 1274, 1326, 1329, 1343, 1379
include\core\string_utils.hpp                  80         96%    102, 138-139
src\ini\file_io.cpp                            24         96%    56
src\lua\linter.cpp                            378         96%    100, 107, 125, 160, 172-173, 228, 320, 355, 369, 528-529, 539-541, 616-617
src\strings\str_parser.cpp                    199         96%    113, 245, 358, 361, 373-375, 399
include\strings\str_ast.hpp                    32         97%    50
src\big\big_archive.cpp                       328         97%    79, 109, 131, 151, 315, 320, 327, 336, 343, 364, 379
src\big\big_diff.cpp                          436         97%    71-72, 121-123, 143, 316, 455, 469, 480, 512, 706-707
src\big\big_packer.cpp                        300         97%    106, 194, 235-236, 253, 264, 404, 459
src\big\big_writer.cpp                        159         97%    241, 290, 297, 303
src\lua\lexer.cpp                             463         97%    258-260, 524-528, 541-542, 875, 891, 955
include\core\text_utils.hpp                   176         98%    172, 232, 243
include\ini\schema_rules.hpp                  361         98%    62-63, 87-88, 132, 429, 495, 538, 709
src\lua\refactor.cpp                          110         98%    76, 135
include\core\path_utils.hpp                    94         99%    158
include\ini\ast.hpp                           213         99%    102, 175-176
include\ini\delimiter_group.hpp               315         99%    530, 555
src\big\big_overlay.cpp                       302         99%    363, 404, 407-408
src\ini\ast.cpp                               445         99%    70, 90, 178, 199
src\ini\ini_parser.cpp                        430         99%    52, 96, 128, 752
src\strings\str_ast.cpp                       254         99%    35-36
include\big\big_archive.hpp                    17        100%
include\big\big_diff.hpp                        9        100%
include\big\big_overlay.hpp                     8        100%
include\big\big_packer.hpp                     17        100%
include\core\endian.hpp                        21        100%
include\core\mmap_file.hpp                      9        100%
include\core\sage_limits.hpp                   12        100%
include\core\stable_vector.hpp                177        100%
include\ini\lexer.hpp                          94        100%
include\ini\parser.hpp                         58        100%
include\ini\schema.hpp                          7        100%
include\lua\ast.hpp                            10        100%
include\lua\lexer.hpp                          12        100%
include\lua\sage_api.hpp                       10        100%
src\big\big_staging.hpp                         5        100%
src\core\encoding.cpp                         101        100%
src\ini\diagnostics.cpp                       107        100%
src\ini\repair.cpp                             61        100%
src\ini\serializer.cpp                        333        100%    232
src\ini\validation_rules.hpp                   49        100%
src\strings\str_serializer.cpp                 62        100%
-------------------------------------------------------------------------
TOTAL                                        7827         97%

Remaining 3% C++ consists of unmockable OS/hardware I/O faults (e.g., sudden disk space exhaustion during `out_file.write()`, physical read truncations) which are exempt from unit testing.
```

## 0.8.0 - 2026-12-10

```text
================================= tests coverage ==================================
_________________ coverage: platform win32, python 3.12.3-final-0 _________________

Name                                     Stmts   Miss  Cover   Missing
----------------------------------------------------------------------
src\lotm\__init__.py                         6      0   100%
src\lotm\__main__.py                         1      0   100%
src\lotm\_io.py                             57      0   100%
src\lotm\big\__init__.py                    25      0   100%
src\lotm\big\__main__.py                     1      0   100%
src\lotm\big\_paths.py                      21      0   100%
src\lotm\big\cli.py                        111      0   100%
src\lotm\big\differ.py                      55      0   100%
src\lotm\big\overlay.py                     24      0   100%
src\lotm\big\packer.py                      38      0   100%
src\lotm\big\unpacker.py                    51      0   100%
src\lotm\cli.py                             32      0   100%
src\lotm\ini\__init__.py                    39      0   100%
src\lotm\ini\cli.py                        206      0   100%
src\lotm\ini\diagnostics.py                 87      0   100%
src\lotm\ini\formatter.py                   46      0   100%
src\lotm\ini\parser.py                      27      0   100%
src\lotm\pipeline\__init__.py                3      0   100%
src\lotm\pipeline\editor.py                470      0   100%
src\lotm\pipeline\stages.py                 63      0   100%
src\lotm\strings\__init__.py                27      0   100%
src\lotm\strings\cli.py                    156      0   100%
src\lotm\strings\diagnostics.py             48      0   100%
src\lotm\strings\formatter.py               34      0   100%
src\lotm\strings\parser.py                  23      0   100%
src\lotm\workspace\__init__.py               8      0   100%
src\lotm\workspace\diagnostic_types.py     126      0   100%
src\lotm\workspace\diagnostics.py          114      0   100%
src\lotm\workspace\duplicates.py            99      0   100%
src\lotm\workspace\index.py                192      0   100%
src\lotm\workspace\preprocessor.py         319      0   100%
src\lotm\workspace\sources.py              249      0   100%
src\lotm\workspace\tracer.py               250      0   100%
----------------------------------------------------------------------
TOTAL                                     3008      0   100%
```

```text
Cpp coverage at 97%.
Name                                  Total lines    Coverage    Missing
-------------------------------------------------------------------------
build\tests\lotm_big_tests.exe               2466         96%
build\tests\lotm_ini_tests.exe               3129         97%
build\tests\lotm_strings_tests.exe           1301         97%
src\ini\parser_utils.hpp                       36         47%    57-68, 95-97, 100-103
src\big\big_staging.cpp                       286         86%    82, 133, 143, 199, 211, 216, 243, 273, 285-290, 315-317, 323-325, 375-376, 379, 386, 395-396, 408-410, 414, 426-427, 442-443, 462-464, 466-467
src\core\mmap_file.cpp                         52         88%    43-44, 62-63, 75-76
include\core\encoding.hpp                      53         92%    48, 78, 88, 102
src\ini\include_resolver.cpp                   38         95%    66, 92
include\core\string_utils.hpp                  80         96%    102, 138-139
src\ini\file_io.cpp                            24         96%    56
src\strings\str_parser.cpp                    199         96%    113, 245, 358, 361, 373-375, 399
include\strings\str_ast.hpp                    32         97%    50
src\big\big_archive.cpp                       328         97%    79, 109, 131, 151, 315, 320, 327, 336, 343, 364, 379
src\big\big_diff.cpp                          436         97%    71-72, 121-123, 143, 316, 455, 469, 480, 512, 706-707
src\big\big_packer.cpp                        300         97%    106, 194, 235-236, 253, 264, 404, 459
src\big\big_writer.cpp                        159         97%    241, 290, 297, 303
include\core\text_utils.hpp                   176         98%    172, 232, 243
include\ini\schema_rules.hpp                  359         98%    63, 88, 132, 429, 495, 538, 709
src\ini\serializer.cpp                        210         98%    38-39, 42-43
include\core\path_utils.hpp                    94         99%    158
include\ini\ast.hpp                           209         99%    95, 168-169
include\ini\delimiter_group.hpp               315         99%    530, 555
src\big\big_overlay.cpp                       302         99%    363, 404, 407-408
src\ini\ast.cpp                               445         99%    70, 90, 178, 199
src\ini\ini_parser.cpp                        395         99%    52, 96, 128, 706
src\strings\str_ast.cpp                       254         99%    35-36
include\big\big_archive.hpp                    17        100%
include\big\big_diff.hpp                        9        100%
include\big\big_overlay.hpp                     8        100%
include\big\big_packer.hpp                     17        100%
include\core\endian.hpp                        21        100%
include\core\mmap_file.hpp                      9        100%
include\core\sage_limits.hpp                   12        100%
include\core\stable_vector.hpp                177        100%
include\ini\diagnostics.hpp                    11        100%
include\ini\lexer.hpp                          94        100%
include\ini\parser.hpp                         58        100%
include\ini\schema.hpp                          7        100%
src\big\big_staging.hpp                         5        100%
src\core\encoding.cpp                         101        100%
src\ini\diagnostics.cpp                        64        100%
src\ini\repair.cpp                             61        100%
src\ini\validation_rules.hpp                   49        100%
src\strings\str_serializer.cpp                 62        100%
-------------------------------------------------------------------------
TOTAL                                        5564         97%

Remaining 3% C++ consists of unmockable OS/hardware I/O faults (e.g., sudden disk space exhaustion during `out_file.write()`, physical read truncations) which are exempt from unit testing.
```


## 0.7.0 - 2026-12-03

```text
================================= tests coverage ==================================
_________________ coverage: platform win32, python 3.12.3-final-0 _________________

Name                                 Stmts   Miss  Cover   Missing
------------------------------------------------------------------
src\lotm\__init__.py                     6      0   100%
src\lotm\__main__.py                     1      0   100%
src\lotm\big\__init__.py                18      0   100%
src\lotm\big\__main__.py                 1      0   100%
src\lotm\big\_paths.py                   5      0   100%
src\lotm\big\cli.py                    111      0   100%
src\lotm\big\differ.py                  41      0   100%
src\lotm\big\overlay.py                 23      0   100%
src\lotm\big\packer.py                  37      0   100%
src\lotm\big\unpacker.py                36      0   100%
src\lotm\cli.py                         30      0   100%
src\lotm\ini\__init__.py                27      0   100%
src\lotm\ini\cli.py                    112      0   100%
src\lotm\ini\diagnostics.py             82      0   100%
src\lotm\ini\formatter.py               28      0   100%
src\lotm\ini\parser.py                  30      0   100%
src\lotm\pipeline\__init__.py            3      0   100%
src\lotm\pipeline\editor.py            271      0   100%
src\lotm\pipeline\stages.py             49      0   100%
src\lotm\workspace\__init__.py           6      0   100%
src\lotm\workspace\diagnostics.py      320      0   100%
src\lotm\workspace\index.py            191      0   100%
src\lotm\workspace\preprocessor.py     311      0   100%
src\lotm\workspace\sources.py          245      0   100%
src\lotm\workspace\tracer.py           250      0   100%
------------------------------------------------------------------
TOTAL                                 2234      0   100%
```

```text
Cpp coverage at 96%.
Name                              Total lines    Coverage    Missing
---------------------------------------------------------------------
build\tests\lotm_big_tests.exe           1379         93%
build\tests\lotm_ini_tests.exe           2551         97%
src\ini\file_io.cpp                       173         82%    59, 99, 109, 123, 183, 214-215, 218-219, 233-234, 246-248, 261-265, 267-268, 270-272, 274-277, 279-280, 319
src\big\big_diff.cpp                      246         88%    149, 197-199, 223, 225-231, 246, 256, 267, 283, 288, 290-294, 296-297, 299, 355, 366, 376, 394
src\big\big_archive.cpp                   537         90%    58, 67, 159, 169, 198, 210, 215, 242, 284-286, 292-294, 348, 360-365, 390, 412, 432, 547, 552, 561, 570, 577, 598, 613, 842-844, 846-847, 849, 854, 863-864, 876-878, 882, 894-895, 910-911, 930-932, 934-935
src\ini\include_resolver.cpp               38         95%    66, 92
include\core\string_utils.hpp              50         98%    95
include\ini\ast.hpp                       233         98%    148-149, 151, 225, 229
src\big\big_packer.cpp                    307         98%    241, 290, 297, 303, 377, 435, 490
src\ini\serializer.cpp                    286         98%    61, 72, 126-127, 130-131, 173
include\core\path_utils.hpp                94         99%    158
src\ini\ast.cpp                           535         99%    145-146, 148
src\ini\ini_parser.cpp                    384         99%    50, 699
src\ini\str_parser.cpp                    123         99%    163
include\big\big_archive.hpp                17        100%
include\big\big_diff.hpp                    3        100%
include\big\big_overlay.hpp                 2        100%
include\big\big_packer.hpp                  1        100%
include\core\endian.hpp                    21        100%
include\ini\lexer.hpp                     120        100%
include\ini\parser.hpp                     18        100%
include\ini\schema.hpp                      7        100%
include\ini\schema_rules.hpp              480        100%    74, 549
src\big\big_overlay.cpp                   101        100%
src\ini\parser_utils.hpp                   10        100%
---------------------------------------------------------------------
TOTAL                                    3786         96%

```

## 0.6.0 - 2026-11-21

```text
================================= tests coverage ==================================
_________________ coverage: platform win32, python 3.12.3-final-0 _________________

Name                            Stmts   Miss  Cover   Missing
-------------------------------------------------------------
src\lotm\__init__.py                6      0   100%
src\lotm\__main__.py                1      0   100%
src\lotm\big\__init__.py           17      0   100%
src\lotm\big\__main__.py            1      0   100%
src\lotm\big\_paths.py              5      0   100%
src\lotm\big\cli.py               104      0   100%
src\lotm\big\differ.py             41      0   100%
src\lotm\big\overlay.py            23      0   100%
src\lotm\big\packer.py             37      0   100%
src\lotm\big\unpacker.py           22      0   100%
src\lotm\cli.py                    30      0   100%
src\lotm\ini\__init__.py           26      0   100%
src\lotm\ini\cli.py                82      0   100%
src\lotm\ini\diagnostics.py        65      0   100%
src\lotm\ini\formatter.py          28      0   100%
src\lotm\ini\parser.py             29      0   100%
src\lotm\pipeline\__init__.py       3      0   100%
src\lotm\pipeline\editor.py       260      0   100%
src\lotm\pipeline\stages.py        49      0   100%
-------------------------------------------------------------
TOTAL                             829      0   100%
```

```text
Cpp coverage at 95%.
Name                                               Total lines    Coverage    Missing
--------------------------------------------------------------------------------------
Lord-of-the-Mods\build\tests\lotm_big_tests.exe           1112         94%
Lord-of-the-Mods\build\tests\lotm_ini_tests.exe           1881         96%
Lord-of-the-Mods\src\ini\file_io.cpp                       173         82%    60, 100, 110, 124, 184, 215-216, 219-220, 234-235, 247-249, 262-266, 268-269, 271-273, 275-278, 280-281, 320
Lord-of-the-Mods\src\big\big_diff.cpp                      246         88%    149, 197-199, 223, 225-231, 246, 256, 267, 283, 288, 290-294, 296-297, 299, 355, 366, 376, 394
Lord-of-the-Mods\include\ini\schema.hpp                     72         93%    80-81, 83-84, 159
Lord-of-the-Mods\src\big\big_archive.cpp                   288         93%    46, 55, 85, 107, 127, 242, 247, 256, 265, 272, 293, 296, 302, 308, 393, 403, 439, 451, 456, 483
Lord-of-the-Mods\src\ini\include_resolver.cpp               38         95%    66, 92
Lord-of-the-Mods\src\big\big_overlay.cpp                   101         96%    170-173
Lord-of-the-Mods\src\ini\ini_parser.cpp                    356         96%    51, 473, 505-512, 514-515, 523, 620
Lord-of-the-Mods\include\ini\ast.hpp                       233         97%    148-149, 151, 225, 229, 239-240, 242
Lord-of-the-Mods\include\core\string_utils.hpp              50         98%    95
Lord-of-the-Mods\src\big\big_packer.cpp                    302         98%    222, 271, 278, 285, 359, 417, 472
Lord-of-the-Mods\src\ini\ast.cpp                           317         98%    47, 72, 118-119, 121
Lord-of-the-Mods\src\ini\serializer.cpp                    286         98%    61, 72, 126-127, 130-131, 173
Lord-of-the-Mods\include\core\path_utils.hpp                94         99%    158
Lord-of-the-Mods\src\ini\str_parser.cpp                    115         99%    144
Lord-of-the-Mods\include\big\big_archive.hpp                 4        100%
Lord-of-the-Mods\include\big\big_diff.hpp                    3        100%
Lord-of-the-Mods\include\big\big_overlay.hpp                 2        100%
Lord-of-the-Mods\include\big\big_packer.hpp                  1        100%
Lord-of-the-Mods\include\core\endian.hpp                    21        100%
Lord-of-the-Mods\include\ini\lexer.hpp                     120        100%
Lord-of-the-Mods\include\ini\parser.hpp                     17        100%
Lord-of-the-Mods\src\ini\parser_utils.hpp                   10        100%
--------------------------------------------------------------------------------------
TOTAL                                                     2849         95%

Remaining 5% C++ consists of unmockable OS/hardware I/O faults (e.g., sudden disk space exhaustion during `out_file.write()`, physical read truncations) which are exempt from unit testing.
```

## 0.5.0 - 2026-11-13

```text
======================== tests coverage =========================
________ coverage: platform win32, python 3.12.3-final-0 ________

Name                         Stmts   Miss  Cover   Missing
----------------------------------------------------------
src\lotm\__init__.py             5      0   100%
src\lotm\__main__.py             1      0   100%
src\lotm\big\__init__.py        17      0   100%
src\lotm\big\__main__.py         1      0   100%
src\lotm\big\cli.py            102      0   100%
src\lotm\big\differ.py          57      0   100%
src\lotm\big\overlay.py         23      0   100%
src\lotm\big\packer.py          43      0   100%
src\lotm\big\unpacker.py        28      0   100%
src\lotm\cli.py                 30      0   100%
src\lotm\ini\__init__.py        22      0   100%
src\lotm\ini\cli.py             74      0   100%
src\lotm\ini\diagnostics.py     62      0   100%
src\lotm\ini\formatter.py       21      0   100%
src\lotm\ini\parser.py          24      0   100%
----------------------------------------------------------
TOTAL                          510      0   100%
```

```text
Cpp coverage at 95%.
Name                              Total lines    Coverage    Missing
---------------------------------------------------------------------
build\tests\lotm_big_tests.exe           1221         93%
build\tests\lotm_ini_tests.exe           1151         97%
src\big\big_diff.cpp                      331         90%    108, 170, 218-220, 244, 246-252, 299, 309, 320, 336, 341, 343-347, 349-350, 352, 418, 462, 473, 483, 488, 504, 526, 533
src\big\big_overlay.cpp                   131         93%    191-196, 199-201
include\ini\schema.hpp                     66         94%    73-74, 76-77
src\big\big_archive.cpp                   384         94%    45, 99, 167, 197, 219, 239, 365, 370, 379, 391, 399, 404, 421, 424, 430, 436, 521, 531, 538, 571, 583, 588, 615
src\big\big_packer.cpp                    345         97%    76, 245, 305, 363, 384, 403, 410, 476, 531
src\ini\parser.cpp                        781         97%    77, 87, 101, 163, 178, 218, 276-277, 280-281, 295-296, 307-309, 650, 767, 1012, 1133-1134, 1171, 1326-1329, 1337, 1346
include\ini\lexer.hpp                     145         99%    51-52
include\big\big_archive.hpp                 4        100%
include\big\big_diff.hpp                    3        100%
include\big\big_overlay.hpp                 2        100%
include\core\endian.hpp                    21        100%
include\ini\ast.hpp                       129        100%
include\ini\parser.hpp                     30        100%
---------------------------------------------------------------------
TOTAL                                    2372         95%

Remaining 5% C++ consists of unmockable OS/hardware I/O faults (e.g., sudden disk space exhaustion during `out_file.write()`, physical read truncations) which are exempt from unit testing.
```

## 0.4.0 - 2026-11-08

```text
================================= tests coverage ==================================
_________________ coverage: platform win32, python 3.12.3-final-0 _________________

Name                       Stmts   Miss  Cover   Missing
--------------------------------------------------------
src\lotm\__init__.py           5      0   100%
src\lotm\__main__.py           1      0   100%
src\lotm\big\__init__.py      17      0   100%
src\lotm\big\__main__.py       1      0   100%
src\lotm\big\cli.py          102      0   100%
src\lotm\big\differ.py        57      0   100%
src\lotm\big\overlay.py       23      0   100%
src\lotm\big\packer.py        43      0   100%
src\lotm\big\unpacker.py      28      0   100%
src\lotm\cli.py               28      0   100%
--------------------------------------------------------
TOTAL                        305      0   100%
```

```text
Cpp coverage at 93%.
Name                              Total lines    Coverage
build\tests\lotm_cpp_tests.exe           1221         93%
src\big\big_diff.cpp                      331         89%
src\big\big_overlay.cpp                   131         93%
src\big\big_archive.cpp                   384         94%
src\big\big_packer.cpp                    345         97%
include\big\big_archive.hpp                 4        100%
include\big\big_diff.hpp                    3        100%
include\big\big_overlay.hpp                 2        100%
include\core\endian.hpp                    21        100%

```

## 0.3.0 - 2026-11-03

```text
========================================================================= tests coverage =========================================================================
________________________________________________________ coverage: platform win32, python 3.12.3-final-0 _________________________________________________________

Name                       Stmts   Miss  Cover   Missing
--------------------------------------------------------
src\lotm\__init__.py           4      0   100%
src\lotm\big\__init__.py      16      0   100%
src\lotm\big\cli.py           76      0   100%
src\lotm\big\differ.py        42      0   100%
src\lotm\big\overlay.py       23      0   100%
src\lotm\big\packer.py        29      0   100%
src\lotm\big\unpacker.py      19      0   100%
--------------------------------------------------------
TOTAL                        209      0   100%
```

```text
Cpp coverage at 97%.
Name                              Total lines    Coverage
build\tests\lotm_cpp_tests.exe            754         97%
src\big\big_archive.cpp                   282         95%
src\big\big_diff.cpp                      112         96%
src\big\big_packer.cpp                    226         98%
include\big\big_archive.hpp                 3        100%
include\big\big_diff.hpp                    3        100%
include\big\big_overlay.hpp                 1        100%
include\core\endian.hpp                    21        100%
src\big\big_overlay.cpp                   106        100%

Remaining 3% C++ consists of unmockable OS/hardware I/O faults (e.g., sudden disk space exhaustion during `out_file.write()`, physical read truncations) which are exempt from unit testing.
```



## 0.2.0 - 2026-11-01

```text
========================================================================= tests coverage =========================================================================
________________________________________________________ coverage: platform win32, python 3.12.3-final-0 _________________________________________________________

Name                       Stmts   Miss  Cover   Missing
--------------------------------------------------------
src\lotm\__init__.py           4      0   100%
src\lotm\big\__init__.py      10      0   100%
src\lotm\big\cli.py           34      0   100%
src\lotm\big\packer.py        14      0   100%
src\lotm\big\unpacker.py      18      0   100%
--------------------------------------------------------
TOTAL                         80      0   100%
```

```text
Cpp coverage at 96%.
Name                              Total lines    Coverage
build\tests\lotm_cpp_tests.exe            375         96%
src\big\big_archive.cpp                   235         94%
src\big\big_packer.cpp                    116         97%
include\big\big_archive.hpp                 3        100%
include\core\endian.hpp                    21        100%

Remaining 4% C++ consists of unmockable OS/hardware I/O faults (e.g., sudden disk space exhaustion during `out_file.write()`, physical read truncations) which are exempt from unit testing.
```

## 0.1.0 - 2026-10

```text
========================================================================= tests coverage =========================================================================
________________________________________________________ coverage: platform win32, python 3.12.3-final-0 _________________________________________________________

Name                       Stmts   Miss  Cover   Missing
--------------------------------------------------------
src\lotm\__init__.py           4      0   100%
src\lotm\big\__init__.py      10      0   100%
src\lotm\big\cli.py           34      0   100%
src\lotm\big\packer.py        14      0   100%
src\lotm\big\unpacker.py      18      0   100%
--------------------------------------------------------
TOTAL                         80      0   100%
```

```text
Cpp coverage at 95%.
Coverage    Total lines    Items
     95%            300    build\tests\lotm_cpp_tests.exe
     93%            161	   src\big\big_archive.cpp
     97%            116	   src\big\big_packer.cpp
    100%              2    include\big\big_archive.hpp
    100%             21	   include\core\endian.hpp

Remaining 5% C++ consists of unmockable OS/hardware I/O faults (e.g., sudden disk space exhaustion during `out_file.write()`, physical read truncations) which are exempt from unit testing.
```
