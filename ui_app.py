"""Local upload interface. Run python ui_app.py, then open http://127.0.0.1:8765."""
import argparse
import base64
import csv
import io
import json
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import zipfile
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError
from experiments.satellite.run_experiment import filters, noise, mse

ROOT = Path(__file__).resolve().parent
MAX_BODY = 24 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 16_000_000
BUSY = threading.Lock()

def encode_png(a):
    b = io.BytesIO()
    pixels = np.uint8(np.clip(np.rint(a), 0, 255))
    if pixels.ndim == 3 and pixels.shape[2] == 1:
        pixels = pixels[:, :, 0]
    Image.fromarray(pixels).save(b, format='PNG')
    return b.getvalue()

def integer(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f'{name} must be an integer from {low} to {high}.')
    return value

def process(payload):
    window = integer(payload.get('window', 3), 'Window size', 1, 9)
    if window % 2 == 0:
        raise ValueError('Window size must be odd.')
    k = integer(payload.get('k', 7), 'k', 1, window * window)
    seed = integer(payload.get('seed', 607), 'Seed', 0, 2**32 - 1)
    limit = integer(payload.get('max_side', 768), 'Maximum side', 128, 1024)
    mode = payload.get('mode', 'simulation')
    if mode not in ('simulation', 'direct'):
        raise ValueError('Choose simulation or direct filtering.')
    levels = payload.get('levels', [5, 10, 20]) if mode == 'simulation' else [0]
    if not isinstance(levels, list) or not levels or len(levels) > 3 or any(type(p) is not int or p not in (5, 10, 20) for p in levels if mode == 'simulation'):
        raise ValueError('Choose noise levels 5%, 10%, or 20%.')
    levels = sorted(set(levels))
    data = payload.get('image', '')
    if not isinstance(data, str) or ',' not in data:
        raise ValueError('Upload an image first.')
    try:
        raw = base64.b64decode(data.split(',', 1)[1], validate=True)
        if len(raw) > 16 * 1024 * 1024:
            raise ValueError('Image file must be at most 16 MB.')
        with Image.open(io.BytesIO(raw)) as uploaded:
            if uploaded.width * uploaded.height > 16_000_000:
                raise ValueError('Image must contain at most 16 million pixels.')
            if uploaded.format not in ('PNG', 'JPEG', 'TIFF', 'BMP', 'WEBP'):
                raise ValueError('Use PNG, JPEG, TIFF, BMP or WebP.')
            if uploaded.mode not in ('1', 'L', 'LA', 'P', 'RGB', 'RGBA'):
                raise ValueError('Use an 8-bit grayscale or RGB image. Export scientific/high-bit-depth images to an 8-bit display image first.')
            im = ImageOps.exif_transpose(uploaded)
            if im.mode in ('RGBA', 'LA') or (im.mode == 'P' and 'transparency' in im.info):
                rgba = im.convert('RGBA')
                bg = Image.new('RGBA', rgba.size, 'white'); bg.alpha_composite(rgba)
                im = bg.convert('RGB')
            else:
                im = im.convert('L' if im.mode in ('1', 'L') else 'RGB')
            original_size = list(im.size)
            im.thumbnail((limit, limit), Image.Resampling.LANCZOS)
            x = np.asarray(im, dtype=np.float64)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError('Could not read this image. Use a valid image of at most 16 million pixels.') from exc
    if x.ndim == 2:
        x = x[:, :, None]
    h, w, c = x.shape
    crop_side = min(96, h, w)
    top, left = (h - crop_side) // 2, (w - crop_side) // 2
    crop = (slice(top, top + crop_side), slice(left, left + crop_side))
    result = {'width': w, 'height': h, 'channels': c, 'original_size': original_size,
              'resized': original_size != [w, h], 'mode': mode, 'window': window,
              'k': k, 'seed': seed, 'crop_side': crop_side, 'channel_means': x.mean((0, 1)).tolist(), 'runs': []}
    archive = io.BytesIO()
    records = []
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
        for p in levels:
            y = noise(x, p / 100, seed) if mode == 'simulation' else x.copy()
            selected, mean_image = filters(y, window, [k])
            images = {'original': x, 'input': y, 'knn': selected[k], 'mean': mean_image}
            prefix = f'noise_{p}' if mode == 'simulation' else 'direct'
            run = {'level': p, 'images': {}, 'crops': {}, 'mse': {}, 'sigma': (x.mean((0, 1)) * p / 100).tolist()}
            for name, a in images.items():
                png = encode_png(a)
                run['images'][name] = 'data:image/png;base64,' + base64.b64encode(png).decode()
                run['crops'][name] = 'data:image/png;base64,' + base64.b64encode(encode_png(a[crop])).decode()
                z.writestr(f'{prefix}/{name}.png', png)
                if name != 'original':
                    run['mse'][name] = mse(x, a) if mode == 'simulation' else None
            # Full precision arrays preserve the actual data used for the scores.
            arrays = io.BytesIO(); np.savez_compressed(arrays, **images)
            z.writestr(f'{prefix}/arrays.npz', arrays.getvalue())
            records.append({'noise_percent': p if mode == 'simulation' else '', 'window': window, 'k': k,
                            **{name + '_mse': score for name, score in run['mse'].items()}})
            result['runs'].append(run)
        out = io.StringIO(); wr = csv.DictWriter(out, records[0].keys()); wr.writeheader(); wr.writerows(records)
        z.writestr('results.csv', out.getvalue())
        meta = {key: value for key, value in result.items() if key != 'runs'}
        meta.update({'levels': levels, 'noise_model': 'zero-mean uniform, sigma=p*original channel mean; bounds +/-sqrt(3)*sigma',
                     'trial_count': 1, 'paired_levels': True, 'borders': 'replicate',
                     'centre_included': True, 'display': 'PNG clipped/rounded to 0..255 only; arrays and MSE not clipped',
                     'reference': 'processed upload before synthetic noise' if mode == 'simulation' else 'No clean reference; restoration MSE unavailable'})
        z.writestr('settings.json', json.dumps(meta, indent=2))
        z.writestr('README.txt', 'Compare PNGs using a shared 0..255 display scale. Full-precision arrays are in each arrays.npz.\nMSE is computed against the processed upload only in simulation mode. Direct mode has no clean reference.\nOne seeded realization per noise level; k and window remain fixed across levels.\nAny resizing and channel conversion are recorded in settings.json.\n')
    result['download'] = base64.b64encode(archive.getvalue()).decode()
    return result

class Handler(BaseHTTPRequestHandler):
    def send(self, status, body, mime='application/json'):
        if not isinstance(body, bytes): body = json.dumps(body).encode()
        self.send_response(status); self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body))); self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff'); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        if self.path in ('/', '/index.html'):
            self.send(200, (ROOT/'web/index.html').read_bytes(), 'text/html; charset=utf-8')
        elif self.path == '/health': self.send(200, {'status': 'ok', 'app': 'gnr607-denoising'})
        else: self.send(404, {'error': 'Not found'})

    def do_POST(self):
        if self.path != '/api/process': return self.send(404, {'error': 'Not found'})
        origin = self.headers.get('Origin')
        if origin and origin not in (f'http://127.0.0.1:{self.server.server_port}', f'http://localhost:{self.server.server_port}'):
            return self.send(403, {'error': 'Use the local application page.'})
        if not BUSY.acquire(blocking=False): return self.send(409, {'error': 'Another image is processing. Try again shortly.'})
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= MAX_BODY: raise ValueError('Upload request is too large or empty.')
            self.send(200, process(json.loads(self.rfile.read(size))))
        except (ValueError, TypeError, KeyError) as exc: self.send(400, {'error': str(exc)})
        except Exception:
            self.send(500, {'error': 'Processing failed. Try a smaller image or window.'})
        finally: BUSY.release()

def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--open-browser', action='store_true', help='Open the app automatically')
    args = parser.parse_args()
    try:
        server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    except OSError:
        # A second click should reuse our existing server, not create duplicates.
        from urllib.request import urlopen
        try:
            with urlopen(f'http://127.0.0.1:{args.port}/health', timeout=2) as response:
                if json.load(response).get('app') != 'gnr607-denoising': raise ValueError()
        except Exception:
            raise SystemExit(f'Port {args.port} is unavailable. Run with --port 8766.')
        import webbrowser
        webbrowser.open(f'http://127.0.0.1:{args.port}')
        return
    if args.open_browser:
        import webbrowser
        threading.Timer(.6, lambda: webbrowser.open(f'http://127.0.0.1:{args.port}')).start()
    print(f'Open http://127.0.0.1:{args.port} — Ctrl+C stops the app.', flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()

if __name__ == '__main__': main()
