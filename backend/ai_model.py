import math
import os
import time
import urllib.request
import uuid
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image, ImageEnhance, ImageFilter

torch.set_num_threads(os.cpu_count() or 4)

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "outputs"
MODELS_DIR = BASE_DIR / "models"
WEIGHTS_PATH = MODELS_DIR / "RealESRGAN_x4plus.pth"
WEIGHTS_URL = (
    "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth"
)

_MODEL = None


class ResidualDenseBlock(nn.Module):
    def __init__(self, num_feat=64, num_grow_ch=32):
        super().__init__()
        self.conv1 = nn.Conv2d(num_feat, num_grow_ch, 3, 1, 1)
        self.conv2 = nn.Conv2d(num_feat + num_grow_ch, num_grow_ch, 3, 1, 1)
        self.conv3 = nn.Conv2d(num_feat + 2 * num_grow_ch, num_grow_ch, 3, 1, 1)
        self.conv4 = nn.Conv2d(num_feat + 3 * num_grow_ch, num_grow_ch, 3, 1, 1)
        self.conv5 = nn.Conv2d(num_feat + 4 * num_grow_ch, num_feat, 3, 1, 1)
        self.lrelu = nn.LeakyReLU(negative_slope=0.2, inplace=True)

    def forward(self, x):
        x1 = self.lrelu(self.conv1(x))
        x2 = self.lrelu(self.conv2(torch.cat((x, x1), 1)))
        x3 = self.lrelu(self.conv3(torch.cat((x, x1, x2), 1)))
        x4 = self.lrelu(self.conv4(torch.cat((x, x1, x2, x3), 1)))
        x5 = self.conv5(torch.cat((x, x1, x2, x3, x4), 1))
        return x5 * 0.2 + x


class RRDB(nn.Module):
    def __init__(self, num_feat=64, num_grow_ch=32):
        super().__init__()
        self.rdb1 = ResidualDenseBlock(num_feat, num_grow_ch)
        self.rdb2 = ResidualDenseBlock(num_feat, num_grow_ch)
        self.rdb3 = ResidualDenseBlock(num_feat, num_grow_ch)

    def forward(self, x):
        out = self.rdb1(x)
        out = self.rdb2(out)
        out = self.rdb3(out)
        return out * 0.2 + x


class RRDBNet(nn.Module):
    def __init__(self, num_in_ch=3, num_out_ch=3, num_feat=64, num_block=23, num_grow_ch=32):
        super().__init__()
        self.conv_first = nn.Conv2d(num_in_ch, num_feat, 3, 1, 1)
        self.body = nn.Sequential(
            *[RRDB(num_feat=num_feat, num_grow_ch=num_grow_ch) for _ in range(num_block)]
        )
        self.conv_body = nn.Conv2d(num_feat, num_feat, 3, 1, 1)
        self.conv_up1 = nn.Conv2d(num_feat, num_feat, 3, 1, 1)
        self.conv_up2 = nn.Conv2d(num_feat, num_feat, 3, 1, 1)
        self.conv_hr = nn.Conv2d(num_feat, num_feat, 3, 1, 1)
        self.conv_last = nn.Conv2d(num_feat, num_out_ch, 3, 1, 1)
        self.lrelu = nn.LeakyReLU(negative_slope=0.2, inplace=True)

    def forward(self, x):
        feat = self.conv_first(x)
        body_feat = self.conv_body(self.body(feat))
        feat = feat + body_feat
        feat = self.lrelu(self.conv_up1(F.interpolate(feat, scale_factor=2, mode="nearest")))
        feat = self.lrelu(self.conv_up2(F.interpolate(feat, scale_factor=2, mode="nearest")))
        return self.conv_last(self.lrelu(self.conv_hr(feat)))


def _get_model() -> RRDBNet:
    global _MODEL
    if _MODEL is not None:
        return _MODEL

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    if not WEIGHTS_PATH.exists():
        print("Downloading official RealESRGAN_x4plus.pth (~64 MB)...", flush=True)
        tmp_path = WEIGHTS_PATH.with_suffix(".tmp")
        urllib.request.urlretrieve(WEIGHTS_URL, tmp_path)
        tmp_path.replace(WEIGHTS_PATH)
        print("Download complete:", WEIGHTS_PATH, flush=True)

    model = RRDBNet(num_in_ch=3, num_out_ch=3, num_feat=64, num_block=23, num_grow_ch=32)
    checkpoint = torch.load(WEIGHTS_PATH, map_location="cpu", weights_only=True)
    state_dict = checkpoint.get("params_ema", checkpoint.get("params", checkpoint))
    model.load_state_dict(state_dict, strict=True)
    model.eval()
    _MODEL = model
    print("Real-ESRGAN x4plus model loaded on CPU.", flush=True)
    return _MODEL


def _sharpness_score(img: Image.Image) -> float:
    """Measure image clarity via Laplacian variance (higher = sharper/clearer)."""
    gray = np.array(img.convert("L"), dtype=np.float32)
    if gray.shape[0] < 3 or gray.shape[1] < 3:
        return 0.0
    lap = (
        -4.0 * gray[1:-1, 1:-1]
        + gray[:-2, 1:-1]
        + gray[2:, 1:-1]
        + gray[1:-1, :-2]
        + gray[1:-1, 2:]
    )
    return float(lap.var())


def _run_tiled(model: RRDBNet, tensor: torch.Tensor, tile_size: int = 192, tile_pad: int = 16) -> torch.Tensor:
    scale = 4
    _, _, h, w = tensor.shape
    if h <= tile_size and w <= tile_size:
        print(f"Enhancing {w}x{h} with Real-ESRGAN x4plus...", flush=True)
        return model(tensor)

    output = torch.zeros((1, 3, h * scale, w * scale), dtype=torch.float32)
    tiles_x = math.ceil(w / tile_size)
    tiles_y = math.ceil(h / tile_size)
    total = tiles_x * tiles_y
    idx = 0

    for y in range(tiles_y):
        for x in range(tiles_x):
            idx += 1
            print(f"Processing tile {idx}/{total}...", flush=True)
            ofs_x, ofs_y = x * tile_size, y * tile_size
            in_x0, in_x1 = ofs_x, min(ofs_x + tile_size, w)
            in_y0, in_y1 = ofs_y, min(ofs_y + tile_size, h)

            pad_x0, pad_x1 = max(in_x0 - tile_pad, 0), min(in_x1 + tile_pad, w)
            pad_y0, pad_y1 = max(in_y0 - tile_pad, 0), min(in_y1 + tile_pad, h)

            tile_out = model(tensor[:, :, pad_y0:pad_y1, pad_x0:pad_x1])

            out_x0, out_x1 = in_x0 * scale, in_x1 * scale
            out_y0, out_y1 = in_y0 * scale, in_y1 * scale
            tile_x0 = (in_x0 - pad_x0) * scale
            tile_x1 = tile_x0 + (in_x1 - in_x0) * scale
            tile_y0 = (in_y0 - pad_y0) * scale
            tile_y1 = tile_y0 + (in_y1 - in_y0) * scale

            output[:, :, out_y0:out_y1, out_x0:out_x1] = tile_out[:, :, tile_y0:tile_y1, tile_x0:tile_x1]

    return output


def enhance_image(input_path: str) -> str:
    """Deblur and enhance a low-resolution/blurred image to crisp clarity using Real-ESRGAN x4plus."""
    t0 = time.time()
    in_file = Path(input_path).resolve()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    orig_img = Image.open(in_file).convert("RGB")
    orig_w, orig_h = orig_img.size
    before_clarity = _sharpness_score(orig_img)

    # Bring blurred/large images into Real-ESRGAN's optimal deblurring receptive field (<= 256px)
    work_img = orig_img
    max_side = 256
    if max(orig_w, orig_h) > max_side:
        ratio = max_side / max(orig_w, orig_h)
        work_img = orig_img.resize(
            (max(1, int(orig_w * ratio)), max(1, int(orig_h * ratio))),
            Image.LANCZOS,
        )
    elif before_clarity < 60.0 and max(orig_w, orig_h) > 160:
        # Extra blur-radius reduction for heavily blurred small images
        work_img = orig_img.resize(
            (max(1, int(orig_w * 0.75)), max(1, int(orig_h * 0.75))),
            Image.LANCZOS,
        )

    img_np = np.array(work_img, dtype=np.float32) / 255.0
    tensor = torch.from_numpy(img_np).permute(2, 0, 1).unsqueeze(0)

    model = _get_model()
    with torch.no_grad():
        out_tensor = _run_tiled(model, tensor)

    out_np = out_tensor.squeeze(0).permute(1, 2, 0).clamp(0.0, 1.0).numpy()
    out_img = Image.fromarray((out_np * 255.0).round().astype(np.uint8), mode="RGB")

    # Clean clarity & edge-definition refinement on the Real-ESRGAN reconstruction
    out_img = out_img.filter(ImageFilter.UnsharpMask(radius=1.5, percent=135, threshold=2))
    out_img = ImageEnhance.Contrast(out_img).enhance(1.06)

    after_clarity = _sharpness_score(out_img)

    unique_name = f"enhanced_{uuid.uuid4().hex[:8]}_{in_file.stem}.png"
    out_file = (OUTPUT_DIR / unique_name).resolve()
    out_img.save(out_file, format="PNG")

    print(
        f"Done in {time.time() - t0:.1f}s | {orig_w}x{orig_h} -> {out_img.size[0]}x{out_img.size[1]} "
        f"| Clarity score: {before_clarity:.1f} -> {after_clarity:.1f} | Saved: {out_file.name}",
        flush=True,
    )
    return str(out_file)
