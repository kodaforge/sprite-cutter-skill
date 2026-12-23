"""Neighbour ownership, crop origin and unsupported-background regression."""
import unittest
import numpy as np
from extract import crop_one, pick_discriminator, keyed_rgba


class ExtractionTests(unittest.TestCase):
    def test_neighbours_and_origin(self):
        rgba = np.zeros((30,40,4),dtype=np.uint8)
        labels = np.zeros((30,40),dtype=int)
        rgba[5:22,5:18] = [200,20,10,255]; labels[5:22,5:18] = 1
        rgba[5:22,19:32] = [10,20,220,255]; labels[5:22,19:32] = 2
        comp = {'id':1,'x0':5,'y0':5,'x1':17,'y1':21}
        cut, rect = crop_one(rgba,labels,comp,4,with_geometry=True)
        self.assertFalse(np.any((cut[...,2] == 220) & (cut[...,3] > 0)))
        x,y,w,h = rect
        restored = np.zeros_like(rgba); restored[y:y+h,x:x+w] = cut
        self.assertTrue(np.array_equal(restored[labels==1],rgba[labels==1]))
        self.assertTrue(np.all(restored[labels==2] == 0))

    def test_neutral_background_rejected(self):
        with self.assertRaises(ValueError): pick_discriminator(np.array([240.,240.,240.]))

    def test_bad_threshold_rejected(self):
        with self.assertRaises(ValueError):
            keyed_rgba(np.zeros((1,1,3)), np.zeros(3),lambda x:x[...,0],10,10)


if __name__ == '__main__': unittest.main()
