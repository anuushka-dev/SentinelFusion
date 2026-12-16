# Third-party notices and distribution scope

The reviewed dependencies are pinned in [the Python lock](../uv.lock), [the frontend lock](../frontend/package-lock.json) and [the Dockerfile](../Dockerfile). Preserve the license and notice files accompanying any dependencies included in a future distribution. A source license for SentinelFusion requires owner confirmation of rights to the inherited material.

| Component | Terms and source |
| --- | --- |
| NumPy, SciPy, scikit-learn | BSD-3-Clause. [NumPy license](https://github.com/numpy/numpy/blob/main/LICENSE.txt) · [SciPy license](https://github.com/scipy/scipy/blob/main/LICENSE.txt) · [scikit-learn license](https://github.com/scikit-learn/scikit-learn/blob/main/COPYING) |
| Apache Arrow and XGBoost | Apache-2.0. [Apache Arrow license](https://github.com/apache/arrow/blob/main/LICENSE.txt) · [XGBoost license](https://github.com/dmlc/xgboost/blob/master/LICENSE) |
| PyTorch and TorchVision | BSD-style project code licenses with separate third-party terms. The wheel profile and the weight artifact have independent terms. [PyTorch license](https://github.com/pytorch/pytorch/blob/v2.14.1/LICENSE) · [TorchVision license](https://github.com/pytorch/vision/blob/v0.29.1/LICENSE) |
| React and Vite | MIT. [React license](https://github.com/facebook/react/blob/main/LICENSE) · [Vite license](https://github.com/vitejs/vite/blob/main/LICENSE) |
| Optional Windows flow capture | Locally installed Wireshark command-line tools and Npcap are external to this package. Wireshark uses the GPL. Npcap has separate use and redistribution terms. [Wireshark FAQ](https://www.wireshark.org/faq.html) · [Npcap licensing](https://npcap.com/) |
| CIC-IDS2017 and the archived derivative | Cite the original source. The archived derivative has unresolved conversion and custody details. Keep it in private local state. [Dataset card](dataset-card.md) · [UNB dataset terms](https://www.unb.ca/cic/datasets/) |
| TorchVision SSDLite checkpoint | Local import from TorchVision's published source with verified SHA-256. Review redistribution rights separately. [Vision model card](model-cards/vision.md) |

This is a dependency review for the local candidate. Review the actual release bill of materials and notices before distributing a container, model, or dataset.
