# Overview

The goal of this repository is to document the game Star Ocean 2 for Playstation 1

#### File Table Encryption

[File Table Encryption](https://github.com/SO2Reversing/Documentation/blob/main/FileTable/File%20Table%20Decryption.md)

#### SLZ Compression

[SLZ Compression](https://github.com/SO2Reversing/Documentation/blob/main/SLZ/SLZ%20Compression.md)

#### Save File Layout and Checksum

[Save File Layout and Checksum Calculation](https://github.com/SO2Reversing/Documentation/blob/main/MemoryCard/MemoryCard%20Save%20Layout.md)

#### Random Number Generation

[Random Number Generation](https://github.com/SO2Reversing/Documentation/blob/main/rng/RandomNumberGeneration.md)


#### Items
[Item Descriptions](https://github.com/SO2Reversing/Documentation/blob/main/Items/4489.md)

#### Battles and Scene Scripts
[Battle Triggers](https://github.com/SO2Reversing/Documentation/blob/main/EnemyParty/Battle%20Triggers.md) - every way a battle starts, encounter groups, music summons, unreachable parties (Death Saucer)  
[Scene Script VM](https://github.com/SO2Reversing/Documentation/blob/main/Scenes/Script%20VM.md) - event script instruction set, commands, area globals  
[Death Saucer](https://github.com/SO2Reversing/Documentation/blob/main/EnemyParty/Death%20Saucer.md) - case study: an enemy nothing can summon, and the Evil Melody slot it was made for  
Tools: `tools/scenes/so2script.py` (script listings with dialog inline, per-scene encounter/battle table), `tools/scenes/so2battles.py` (battle trigger report)

#### Text and Dialog
[Text Formats](https://github.com/SO2Reversing/Documentation/blob/main/Text/Text%20Formats.md) - encoding, control codes, fonts, every text source, and the extraction tool `tools/text/so2text.py`
