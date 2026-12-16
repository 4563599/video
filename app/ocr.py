"""识别画面里的文字和代码。有能用的显卡就用显卡，没有就用处理器。"""
import time

import numpy as np

DETECT = "models/ocr_det.onnx"
READ = "models/ocr_rec.onnx"
GROUP = 6      # 一次识别几行文字
STEP = 320     # 文字行的宽度按这个数取整，显卡不用为每种宽度重新准备


def open_session(path, gpu):
    import onnxruntime

    options = onnxruntime.SessionOptions()
    options.log_severity_level = 4
    providers = ["CPUExecutionProvider"]
    if gpu:
        options.enable_mem_pattern = False
        providers.insert(0, ("DmlExecutionProvider", {"performance_preference": "high_performance"}))
    return onnxruntime.InferenceSession(path, options, providers=providers)


class Ocr:
    def __init__(self, strip=False):
        """strip：只看字幕那一条画面。默认设置会把扁长的图放大很多倍，又慢又没必要。"""
        from rapidocr_onnxruntime import RapidOCR

        size = {"det_limit_side_len": 1280, "det_limit_type": "max"} if strip else {}
        self.engine = RapidOCR(det_model_path=DETECT, rec_model_path=READ, **size)
        self.last = None  # 上一张图，和其中每一行的位置、文字
        self.gpu = False
        try:
            self.use(gpu=True)
            sample = [np.full((48, 600, 3), 255, np.uint8)] * GROUP
            self.recognize(sample)  # 第一次要准备，不算时间
            begin = time.monotonic()
            self.recognize(sample)
            self.gpu = time.monotonic() - begin < 2
        except Exception:
            pass  # 没有显卡，或者驱动太旧
        if not self.gpu:
            self.use(gpu=False)

    def use(self, gpu):
        self.engine.text_det.infer.session = open_session(DETECT, gpu)
        self.engine.text_rec.session.session = open_session(READ, gpu)
        self.gpu = gpu

    def recognize(self, lines):
        """识别一批已经裁好的文字行，返回 [(文字, 可信度)]。"""
        reader = self.engine.text_rec
        groups = {}
        for i, line in enumerate(lines):
            width = -(-line.shape[1] * 48 // line.shape[0])
            groups.setdefault(max(1, -(-width // STEP)) * STEP, []).append(i)
        found = [("", 0.0)] * len(lines)
        for width, members in groups.items():
            for at in range(0, len(members), GROUP):
                part = members[at:at + GROUP]
                batch = np.zeros((GROUP, 3, 48, width), np.float32)
                for n, i in enumerate(part):
                    batch[n] = reader.resize_norm_img(lines[i], width / 48)
                results = reader.postprocess_op(reader.session(batch)[0])
                for n, i in enumerate(part):
                    found[i] = results[n]
        return found

    def known(self, image, box):
        """这一行和上一张图里的一模一样时，直接用上次的结果。"""
        if self.last is None or self.last[0].shape != image.shape:
            return None
        picture, lines = self.last
        for old, result in lines:
            if np.abs(old - box).max() <= 3:
                x1, y1 = np.maximum(box.min(axis=0).astype(int), 0)
                x2, y2 = box.max(axis=0).astype(int) + 1
                change = np.abs(image[y1:y2, x1:x2].astype(np.int16) - picture[y1:y2, x1:x2])
                return result if int((change.max(axis=2) > 40).sum()) < 4 else None
        return None

    def read(self, image, least=0.5):
        """识别一张图，返回 [(左, 上, 右, 下, 文字, 可信度)]。"""
        try:
            return self.read_once(image, least)
        except Exception:
            if not self.gpu:
                raise
            self.use(gpu=False)  # 显卡中途出问题，换成处理器接着做
            return self.read_once(image, least)

    def read_once(self, image, least):
        engine = self.engine
        height, width = image.shape[:2]
        steps = {}
        image, ratio_h, ratio_w = engine.preprocess(image)
        steps["preprocess"] = {"ratio_h": ratio_h, "ratio_w": ratio_w}
        image, steps = engine.maybe_add_letterbox(image, steps)
        boxes, _ = engine.auto_text_det(image)
        if boxes is None:
            self.last = None
            return []
        results = [self.known(image, box) for box in boxes]
        fresh = [i for i, result in enumerate(results) if result is None]
        lines = engine.get_crop_img_list(image, [boxes[i] for i in fresh])
        for i, result in zip(fresh, self.recognize(lines)):
            results[i] = result
        self.last = image, list(zip(boxes, results))
        found = []
        for points, (text, score) in zip(engine._get_origin_points(boxes, steps, height, width), results):
            if score >= least and text.strip():
                left, top = points.min(axis=0)
                right, bottom = points.max(axis=0)
                found.append((float(left), float(top), float(right), float(bottom), text.strip(), float(score)))
        return found
