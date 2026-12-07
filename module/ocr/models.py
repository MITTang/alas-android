from module.base.decorator import cached_property
from module.logger import logger


def _make_ocr(**kwargs):
    """
    移植层：ALAS 的 OCR 走 cnocr 1.2.2 → mxnet，而 mxnet 的 aarch64 轮子链接 ARM PL
    （libarmpl_lp64_mp.so / libamath.so），安卓容器里加载不了，`import mxnet` 直接 OSError。
    cnocr 不可用时换 onnxruntime 版 RapidOCR，接口在 module/ocr/rapid_ocr.py 里对齐。
    """
    try:
        from module.ocr.al_ocr import AlOcr
        return AlOcr(**kwargs)
    except Exception as e:
        logger.warning(f'cnocr/mxnet 不可用（{type(e).__name__}: {e}），改用 RapidOCR')
        from module.ocr.rapid_ocr import RapidOcr
        return RapidOcr(**kwargs)


class OcrModel:
    @cached_property
    def azur_lane(self):
        # Folder: ./bin/cnocr_models/azur_lane
        # Size: 3.25MB
        # Model: densenet-lite-gru
        # Epoch: 15
        # Validation accuracy: 99.43%
        # Font: Impact, AgencyFB-Regular, MStiffHeiHK-UltraBold
        # Charset: 0123456789ABCDEFGHIJKLMNPQRSTUVWXYZ:/- (Letter 'O' and <space> is not included)
        # _num_classes: 39
        return _make_ocr(model_name='densenet-lite-gru', model_epoch=15, root='./bin/cnocr_models/azur_lane',
                         name='azur_lane')

    @cached_property
    def azur_lane_jp(self):
        # Folder: ./bin/cnocr_models/azur_lane_jp
        # Size: 3.25MB
        # Model: densenet-lite-gru
        # Epoch: 20
        # Validation accuracy: 99.01%
        # Font: Impact, VibeMO Compressed Pro Thin, Folk R, Source Han Serif JP
        # Charset: 0123456789ABCDEFGHIJKLMNPQRSTUVWXYZ:/- (Letter 'O' and <space> is not included)
        # _num_classes: 39
        return _make_ocr(model_name='densenet-lite-gru', model_epoch=20, root='./bin/cnocr_models/azur_lane_jp',
                         name='azur_lane_jp')

    @cached_property
    def cnocr(self):
        # Folder: ./bin/cnocr_models/cnocr
        # Size: 9.51MB
        # Model: densenet-lite-gru
        # Epoch: 39
        # Validation accuracy: 99.04%
        # Font: Various
        # Charset: Number, English character, Chinese character, symbols, <space>
        # _num_classes: 6426
        return _make_ocr(model_name='densenet-lite-gru', model_epoch=39, root='./bin/cnocr_models/cnocr', name='cnocr')

    @cached_property
    def jp(self):
        return _make_ocr(model_name='densenet-lite-gru', model_epoch=125, root='./bin/cnocr_models/jp', name='jp')

    @cached_property
    def tw(self):
        # Folder: ./bin/cnocr_models/tw
        # Size: 8.43MB
        # Model: densenet-lite-gru
        # Epoch: 63
        # Validation accuracy: 99.24%
        # Font: Various, 6 kinds
        # Charset: Numbers, Upper english characters, Chinese traditional characters
        # _num_classes: 5322
        return _make_ocr(model_name='densenet-lite-gru', model_epoch=63, root='./bin/cnocr_models/tw', name='tw')


OCR_MODEL = OcrModel()
