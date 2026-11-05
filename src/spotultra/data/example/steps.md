# Processing an example report image

A user shares an image of an interactive report they like. SpotUltra keeps it in the catalog and turns it into standardised reference material, in layers, from the canvas forward and from the top down. The work is mechanical where it can be and yours where it must be: each step writes an image, you look at it, and you accept it or rerun the step with the box you see.

`spotultra example --file <image>` stores the image in the catalog as an example, by GUID, once. `spotultra example` reports every example's state and the one next step; `spotultra example <example>` reports one. Run the step it names, look at the file it wrote (open the image), then run `spotultra example <example>` again. Stop when `next` says the example is staged. Never describe an image from memory: open the file.

Everything that can be extracted from an image is a target, listed in SpotUltra's data (`targets.yaml`); the example's `stage.json` lists every target with its status: pending until a step runs, captured with its file and the box it came from, or absent when the image has no such thing. An example is staged when no target is pending.

Steps, each writing into the example's stage folder:

1. `canvas`: strips everything outside the report canvas (window chrome, frame, shadow) into `canvas-content.png`. Confirm the result holds the whole canvas and nothing else; otherwise rerun with `--box left,top,right,bottom` in pixels of the raw image.
2. `background`: removes every panel, text and chart, leaving what the canvas itself looks like, into `canvas-background.png`, and records whether it is one colour or varies (bands, a gradient), which means a background image. Confirm the file shows no content.
3. `layers`: finds the panels on the canvas and cuts one image per layer on the background, so position is kept: `canvas-header.png` (logo, company, title), `canvas-navigation.png` (page buttons), `canvas-figures.png` (the figure cards), `canvas-slicers.png` (the filters), `canvas-chart-area.png` (the charts and tables). The step lists the panels it found (p1, p2, ...) and which boxes each layer holds. Confirm each image holds only its layer; refine a layer with `--layer <name>` and one edit: `--drop <panel>`, `--keep <panel>` (moving it from the layer that held it), `--exclude left,top,right,bottom` in pixels of canvas-content.png to paint the background back over a region, `--box left,top,right,bottom` to set the region outright, or `--box none` for a layer the image does not have.
