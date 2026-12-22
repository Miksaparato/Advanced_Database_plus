# Vendored traditional-to-simplified character map

`t2s_characters.json` is derived from OpenCC `data/dictionary/TSCharacters.txt`
(<https://github.com/BYVoid/OpenCC>), taking the first simplified value of each
single-character entry. OpenCC is licensed under Apache-2.0; see
`OPENCC_LICENSE.txt` in this directory. The map is vendored so both the Spark
jobs and the API run offline without an extra Python dependency.
