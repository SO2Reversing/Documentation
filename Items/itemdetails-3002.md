This file stores more item details such as stats etc

File 3002 is SLZ compressed (mode 2). Decompressed it is 49104 bytes = exactly 1023 records of 48 bytes, one per item in item order.

Record layout (from the 010 Editor template 3002Itemdata.bt):

| Offset | Type | Field |
|---|---|---|
| 0x00 | int | price |
| 0x04 | int | who can use (looks like a character bitmask, 0xFFF = all 12 characters) |
| 0x08 | short | melee attack |
| 0x0A | short | ? |
| 0x0C | short | hit |
| 0x0E | short | mag |
| 0x10 | short | ac |
| 0x12 | short | avd |
| 0x14 | char x4 | ? |
| 0x18 | char | guts |
| 0x19 | char | stm |
| 0x1A | char | luc |
| 0x1B | char | crt |
| 0x1C | char x10 | element resistances: Et, Wt, Fr, Wd, Th, St, Vc, Lg, Dk, Vd |
| 0x26 | short | ? |
| 0x28 | short | special effect |
| 0x2A | char | category |
| 0x2B | char | loot pool |
| 0x2C | char | ? |
| 0x2D | char | maybe sub category |
| 0x2E | char x2 | ? |

Examples: item 1 Magic Canvas price 1000; item 120 Emerald Ring price 64800, who can use 0xFFF;
item 600 Thunder Punch Hand price 18500, melee attack 420, hit 50.
