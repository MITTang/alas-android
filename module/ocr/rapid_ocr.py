"""
RapidOCR 版的 OCR 后端（手机移植层）

为什么存在：
    上游 ALAS 的 OCR 全靠 cnocr 1.2.2，而 cnocr 1.2.2 依赖 mxnet。
    mxnet 的 aarch64 轮子（1.9.0 / 1.9.1）是链接 ARM Performance Libraries 编译的，
    容器里没有 libarmpl_lp64_mp.so / libamath.so，`import mxnet` 直接 OSError，
    于是所有 OCR（切章节、读关卡名、读活动标题）都会崩。
    安卓容器里能跑的是 onnxruntime 版的 RapidOCR，所以这里做一个接口兼容的替身，
    让 module/ocr/models.py 在 cnocr 不可用时自动切换过来。

接口按 module/ocr/al_ocr.py 里 AlOcr 实际被调用的那部分实现：
    ocr / ocr_for_single_line / ocr_for_single_lines
    atomic_ocr / atomic_ocr_for_single_line / atomic_ocr_for_single_lines
    set_cand_alphabet / debug / close
返回值跟 cnocr 对齐：单行返回「字符列表」，多行返回「字符列表的列表」。
"""
import time

import cv2
import numpy as np

from module.logger import logger


def _sorted_text(result):
    """RapidOCR 的结果按阅读顺序（上→下、左→右）拼成一行文字"""
    if not result:
        return ''
    boxes = []
    for item in result:
        try:
            box, text, score = item[0], item[1], item[2]
        except (IndexError, TypeError):
            continue
        if not text:
            continue
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        boxes.append((sum(ys) / len(ys), sum(xs) / len(xs), str(text)))
    boxes.sort(key=lambda b: (round(b[0] / 12), b[1]))
    return ''.join(b[2] for b in boxes)


class RapidOcr:
    """名字沿用 AlOcr / cnocr 的那套，参数收下但不用"""

    # 上游 statistics/drop_statistics.py 会读这个属性
    CNOCR_CONTEXT = 'cpu'
    # 兼容 module/base/resource.py 里的释放逻辑
    _model_loaded = True

    def __init__(self, model_name=None, model_epoch=None, cand_alphabet=None,
                 root=None, context='cpu', name=None):
        self._name = name or model_name or 'ocr'
        self._cand_alphabet = cand_alphabet
        self._engine = None
        self._fail = False

    # ---- 内部 ----
    @property
    def engine(self):
        if self._engine is None and not self._fail:
            try:
                from rapidocr_onnxruntime import RapidOCR
                self._engine = RapidOCR()
                logger.info(f'RapidOCR loaded for model "{self._name}"')
            except Exception as e:
                self._fail = True
                logger.error(f'RapidOCR 初始化失败: {type(e).__name__}: {e}')
        return self._engine

    def _read(self, img):
        """一张灰度图 → 一行文字"""
        if self.engine is None:
            return ''
        if img is None:
            return ''
        img = np.asarray(img)
        if img.ndim == 3:
            img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY if img.shape[2] == 3 else cv2.COLOR_BGRA2GRAY)
        if img.dtype != np.uint8:
            img = np.clip(img, 0, 255).astype(np.uint8)
        if img.size == 0:
            return ''
        h, w = img.shape[:2]
        # 游戏里这些字都很小（高度 10~20px），放大一点 RapidOCR 才认得准
        scale = 1.0
        if h < 32:
            scale = max(1.0, 32.0 / max(h, 1))
        if w * scale < 16:
            scale = max(scale, 16.0 / max(w, 1))
        if scale > 1.0:
            img = cv2.resize(img, (int(round(w * scale)), int(round(h * scale))),
                             interpolation=cv2.INTER_CUBIC)
        bgr = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        # ALAS 传进来的基本都是裁好的一行文字。RapidOCR 的检测模型会把
        # 「25000」切成 250 | 6000 这种碎片，一行字干脆跳过检测直接识别。
        # 只有长得像多行（高宽比 >= 1.2 且高度够）时才走检测+拼接。
        multi_line = h >= 90 and w / max(h, 1) < 0.85
        try:
            if multi_line:
                result, _ = self.engine(bgr, use_det=True, use_cls=False, use_rec=True)
                return _sorted_text(result)
            result, _ = self.engine(bgr, use_det=False, use_cls=False, use_rec=True)
        except Exception as e:
            logger.warning(f'RapidOCR 识别失败: {type(e).__name__}: {e}')
            return ''
        if not result:
            return ''
        # use_det=False 时返回 [[text, score], ...]，不是 [[box, text, score], ...]
        texts = []
        for item in result:
            if isinstance(item, str):
                texts.append(item)
            elif isinstance(item, (list, tuple)) and len(item) == 2 and isinstance(item[0], str):
                texts.append(item[0])
        if texts:
            return ''.join(texts).strip()
        return _sorted_text(result)

    def _filter(self, text, cand_alphabet):
        if not text:
            return []
        if cand_alphabet:
            return [c for c in text if c in cand_alphabet]
        return list(text)

    def _lines(self, img_list, cand_alphabet):
        return [self._filter(self._read(img), cand_alphabet) for img in img_list]

    # ---- 对外的 cnocr 风格接口 ----
    def set_cand_alphabet(self, cand_alphabet=None):
        self._cand_alphabet = cand_alphabet
        return True

    def ocr(self, img_fp):
        return self._filter(self._read(img_fp), self._cand_alphabet)

    def ocr_for_single_line(self, img_fp):
        return self.ocr(img_fp)

    def ocr_for_single_lines(self, img_list):
        return self._lines(img_list, self._cand_alphabet)

    def atomic_ocr(self, img_fp, cand_alphabet=None):
        return self._filter(self._read(img_fp), cand_alphabet)

    def atomic_ocr_for_single_line(self, img_fp, cand_alphabet=None):
        return self.atomic_ocr(img_fp, cand_alphabet)

    def atomic_ocr_for_single_lines(self, img_list, cand_alphabet=None):
        start = time.time()
        result = self._lines(img_list, cand_alphabet)
        logger.debug(f'RapidOCR batch {len(img_list)} lines in {time.time() - start:.2f}s')
        return result

    def debug(self, img_list):
        return None

    def close(self):
        self._engine = None
        return True
