All inventory item images (title images, description glyphs and 3D model textures) are in 4489.

The index information of where to retrieve each inventory file is stored in file 3000.
At position: 38b8h

The data is stored as sector offset : length (sectors), two 16-bit values per item, 1024 entries.
e.g. item 1 = 0000 : 000E (sector 0, 14 sectors), item 2 = 000E : 000B

Multiply by 2048 to get the byte offset and length.
The range holds two SLZ blocks: the title/description, then the 3D model with its texture. See 4489.md.
