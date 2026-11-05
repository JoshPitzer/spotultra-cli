# Processing an example report image

A user shares an image of an interactive report they like. SpotUltra turns it into standardised reference material for a template, in layers, from the canvas forward and from the top down. The work is mechanical where it can be and yours where it must be: each step writes an image, you look at it, and you accept it or rerun the step with the box you see.

`spotultra example <template> --file <image>` stores the image with the template as an example, by GUID. `spotultra example <template>` reports every example's state and the one next step; `spotultra example <template> <example>` reports one. Run the step it names, look at the file it wrote (open the image), then run `spotultra example <template> <example>` again. Stop when `next` says the example is staged. Never describe an image from memory: open the file.

Everything that can be extracted from an image is a target, listed in SpotUltra's data (`targets.yaml`); the example's `stage.json` lists every target with its status: pending until a step runs, captured with its file and the box it came from, or absent when the image has no such thing. An example is staged when no target is pending.

Steps, each writing into the example's stage folder:

1. `canvas`: strips everything outside the report canvas (window chrome, frame, shadow) into `canvas-content.png`. Confirm the result holds the whole canvas and nothing else; otherwise rerun with `--box left,top,right,bottom` in pixels of the raw image.
2. `background`: removes every panel, text and chart, leaving what the canvas itself looks like, into `canvas-background.png`, and records whether it is one colour or varies (bands, a gradient), which means a background image. Confirm the file shows no content.
3. `layers`: cuts the canvas into one image per layer on the background, so position is kept: `canvas-header.png` (logo, company, title), `canvas-navigation.png` (page buttons), `canvas-slicers.png` (the filters), `canvas-chart-area.png` (the charts and tables). Confirm each holds only its layer; rerun one with `--layer <name> --box left,top,right,bottom` in pixels of canvas-content.png when it does not, and take out a layer the image does not have with `--layer <name> --box none`.
