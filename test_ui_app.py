import base64
import io
import json
import unittest
import zipfile
import numpy as np
from PIL import Image
from core import smooth_both
from ui_app import process

class UITests(unittest.TestCase):
    def payload(self, **changes):
        a=np.arange(64,dtype=np.uint8).reshape(8,8)*3
        b=io.BytesIO();Image.fromarray(a).save(b,format='PNG')
        p={'image':'data:image/png;base64,'+base64.b64encode(b.getvalue()).decode(),
           'window':3,'k':4,'seed':607,'mode':'simulation','levels':[5,10,20],'max_side':128}
        p.update(changes);return p

    def test_simulation_and_download_match_manual(self):
        r=process(self.payload());self.assertEqual(len(r['runs']),3)
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(r['download']))) as z:
            meta=json.loads(z.read('settings.json'));self.assertEqual(meta['k'],4)
            for run in r['runs']:
                a=np.load(io.BytesIO(z.read(f'noise_{run["level"]}/arrays.npz')))
                knn,mean=smooth_both(a['input'][:,:,0].tolist(),3,4)
                np.testing.assert_allclose(a['knn'][:,:,0],knn)
                np.testing.assert_allclose(a['mean'][:,:,0],mean)
                self.assertAlmostEqual(run['mse']['knn'],float(((a['original']-a['knn'])**2).mean()))

    def test_direct_has_no_invented_mse(self):
        r=process(self.payload(mode='direct',k=1))
        self.assertEqual(len(r['runs']),1)
        self.assertTrue(all(v is None for v in r['runs'][0]['mse'].values()))
        self.assertEqual(r['runs'][0]['images']['input'],r['runs'][0]['images']['knn'])

    def test_full_k_equals_mean(self):
        r=process(self.payload(k=9,levels=[20]))['runs'][0]
        self.assertAlmostEqual(r['mse']['knn'],r['mse']['mean'])

    def test_invalid_settings_and_image(self):
        for changes in ({'k':10},{'window':4},{'levels':[99]},{'image':'not an image'},{'seed':-1}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):process(self.payload(**changes))

    def test_rgb_resize_metadata(self):
        a=np.full((140,280,3),100,dtype=np.uint8);b=io.BytesIO();Image.fromarray(a).save(b,format='PNG')
        r=process(self.payload(image='data:image/png;base64,'+base64.b64encode(b.getvalue()).decode(),levels=[5]))
        self.assertTrue(r['resized']);self.assertEqual((r['width'],r['height'],r['channels']),(128,64,3))

if __name__=='__main__':unittest.main()
