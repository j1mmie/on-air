# Enclosure

The enclosure is a 3D-printed case for the sign. The LED matrix and its board
sit between a front frame and a back frame, and four bolts hold it all together.

## Parts

| Part | File | Print | What it does |
| --- | --- | --- | --- |
| Front frame | `front-frame` | 1 | Goes around the face of the LED matrix. |
| Back frame | `back-frame` | 1 | Holds the matrix from behind. |
| Back panel | `back-panel` | 1 | Covers the board, and snaps in and out. |
| Peg | `peg4x` | 4 | Lines up the two frames. |

Each part is in `print/` as a 3MF file and an STL file. Use the 3MF if your
slicer opens it. `on-air.step` is the full design, for anyone who wants to
change it.

## You will also need

- An [Adafruit Matrix Portal S3](https://www.adafruit.com/product/5778).
- A [64 × 32 RGB LED matrix with a 2.5 mm pitch](https://www.adafruit.com/product/5036) (160 × 80 mm).
- Four M3 bolts and four M3 nuts. Bolts are about 5–8 mm long; check the
  length against your printed frames before buying.
- A USB-C cable and power supply.

## Printing

- Frames need a print bed of at least 195 × 115 mm.
- Parts are already oriented. Print them as they load.
- Frames need supports. The pegs and back panel do not.
- PLA works well. Use 0.2 mm layers, 15–20% infill and 3 walls.
- Print all four pegs together. They are small and quick.

## Assembly

1. Plug the Matrix Portal into the back of the LED matrix. Adafruit's guide for
   the board shows how.
2. Lay the front frame face down. Set the matrix into it, also face down.
3. Fit the four pegs into their holes.
4. Place the back frame on top, so that the pegs fit into it.
5. Bolt the frames together with the M3 bolts and nuts, clamping the matrix
   between them.
6. Snap the back panel into the back frame to cover the board.

To take it apart, remove the bolts.
