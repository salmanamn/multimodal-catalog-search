# Data licence and attribution

The code in this repository is MIT-licensed ([LICENSE](LICENSE)). The catalog data is not ours.

## Amazon Berkeley Objects (ABO)

This project searches a slice of the **Amazon Berkeley Objects (ABO) dataset**, licensed under the
**Creative Commons Attribution 4.0 International Public License (CC BY 4.0)**:
https://creativecommons.org/licenses/by/4.0/

- **Credit for the data, including all images:** Amazon.com.
- **Credit for building the dataset:** the ABO team at Amazon and UC Berkeley: Collins et al., *ABO: Dataset and
  Benchmarks for Real-World 3D Object Understanding*, CVPR 2022 (https://arxiv.org/abs/2110.06199).
- **Source:** https://amazon-berkeley-objects.s3.amazonaws.com/index.html
- **What this repository holds:** `dataset/slice.csv`, a selection of 5,000 listings (item id, image id and path,
  image size, product type, English colour, brand and item name, whitespace collapsed to single spaces), and
  checksums of the source files and the selected images. **No images are committed:** `scripts/fetch_images.py`
  downloads them from the source, unaltered, into the gitignored `data/` folder.
- **Changes:** selection only (rules in [docs/decisions.md](docs/decisions.md), D3); no pixels altered.
- The AWS Open Data registry lists the dataset as CC BY-NC 4.0 while the dataset's own page and licence file say
  CC BY 4.0. This project is a non-commercial portfolio, so it meets either; D2 records which text was read.

Product names, brands and images are the property of their owners and are used here only to demonstrate search.
