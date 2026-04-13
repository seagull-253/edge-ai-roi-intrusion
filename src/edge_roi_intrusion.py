"""
===========================================================
EDGE ROI INTRUSION (Edge AI Demo) - YOLO + ROI + Event Log
===========================================================

MỤC TIÊU (Purpose)
- Chạy AI phát hiện người (YOLO) trực tiếp trên laptop (edge).
- Cho phép người dùng chọn ROI (vùng cấm/vùng quan tâm).
- A) Chống báo sai: chỉ xác nhận xâm nhập khi người ở trong ROI liên tục HOLD_SEC giây.
- B) Ghi lại sự kiện: lưu snapshot + ghi log JSONL (mỗi dòng 1 event).

CÁCH CHẠY (Run)
- powershell:
 cd "E:\Project cá nhân\Edge Camera\edge-cam"
.\.venv\Scripts\python.exe .\edge_roi_intrusion.py

-----------------------------------------------------------
MỤC LỤC (TOC)
  [0] Cấu hình nhanh (Config constants)
  [1] Tiện ích (Utilities)
      [1.1] open_camera()         - mở camera ổn định trên Windows
      [1.2] select_roi()          - chọn ROI bằng chuột
      [1.3] append_event_log()    - ghi event log JSONL
      [1.4] save_snapshot()       - lưu ảnh snapshot
  [2] Xử lý chính (Main loop)
      [2.1] detect_and_draw()     - YOLO detect + vẽ bbox + tính intrusion
      [2.2] intrusion_state_machine() - logic ARMING -> CONFIRMED
  [3] Entry point
      [3.1] main()                - ghép các phần lại, chạy chương trình
-----------------------------------------------------------
"""

# =========================
# [0] CẤU HÌNH NHANH
# =========================
import cv2
import time
import os
import json
from typing import Optional, Tuple, Dict, Any
from ultralytics import YOLO

CAM_INDEX = 0          # đổi 1/2 nếu không mở được camera
CONF = 0.35            # độ tự tin YOLO (tăng lên 0.45 nếu báo sai nhiều)
IMGSZ = 640            # giảm 480 nếu máy yếu/giật
HOLD_SEC = 0.6         # A) phải ở trong ROI liên tục >= HOLD_SEC mới xác nhận INTRUSION

SNAP_DIR = "snapshots"
EVENT_DIR = "events"
EVENT_LOG_PATH = os.path.join(EVENT_DIR, "events.jsonl")


# =========================
# [1] TIỆN ÍCH (UTILITIES)
# =========================
def open_camera(cam_index: int) -> cv2.VideoCapture:
    """
    Mục đích:
        Mở camera trên Windows theo cách ổn định (ưu tiên CAP_DSHOW).
    Tham số:
        cam_index: chỉ số camera (0/1/2...)
    Trả về:
        cv2.VideoCapture đã mở thành công.
    Tác dụng phụ:
        Nếu không mở được -> raise RuntimeError.
    """
    cap = cv2.VideoCapture(cam_index, cv2.CAP_DSHOW)
    if not cap.isOpened():
        cap = cv2.VideoCapture(cam_index)  # fallback
    if not cap.isOpened():
        raise RuntimeError(f"Không mở được camera. Hãy thử CAM_INDEX = {cam_index+1} hoặc {cam_index+2}.")
    return cap


def select_roi(frame) -> Optional[Tuple[int, int, int, int]]:
    """
    Mục đích:
        Cho người dùng kéo-thả chuột để chọn ROI (vùng cấm/vùng quan tâm).
    Tham số:
        frame: ảnh (numpy array) dùng làm nền để chọn ROI
    Trả về:
        (x, y, w, h) nếu chọn ROI thành công
        None nếu người dùng hủy (w == 0 hoặc h == 0)
    Tác dụng phụ:
        Mở 1 cửa sổ 'Select ROI' và chờ thao tác người dùng.
    """
    hint = "Drag to select ROI (restricted zone) then press ENTER. (Press C to cancel)"
    frame_copy = frame.copy()
    cv2.putText(frame_copy, hint, (10, 30),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)

    roi = cv2.selectROI("Select ROI", frame_copy, fromCenter=False, showCrosshair=True)
    cv2.destroyWindow("Select ROI")

    x, y, w, h = [int(v) for v in roi]
    if w == 0 or h == 0:
        return None
    return x, y, w, h


def append_event_log(event: Dict[str, Any], log_path: str) -> None:
    """
    Mục đích:
        Ghi log sự kiện theo dạng JSON Lines (JSONL): mỗi dòng là 1 JSON.
        Format này dễ parse và dễ kiểm tra lịch sử.
    Tham số:
        event: dict chứa thông tin sự kiện (timestamp, persons, intrusion, snapshot path,...)
        log_path: đường dẫn file log, ví dụ events/events.jsonl
    Trả về:
        None
    Tác dụng phụ:
        Tạo thư mục 'events' nếu chưa có, và append 1 dòng vào file log.
    """
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")


def save_snapshot(frame, snap_dir: str) -> str:
    """
    Mục đích:
        Lưu ảnh snapshot tại thời điểm intrusion được xác nhận.
    Tham số:
        frame: frame hiện tại (đã vẽ overlay) để lưu làm bằng chứng
        snap_dir: thư mục lưu ảnh (mặc định 'snapshots')
    Trả về:
        đường dẫn file ảnh vừa lưu
    Tác dụng phụ:
        Tạo thư mục snapshots nếu chưa có và ghi file .jpg.
    """
    os.makedirs(snap_dir, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    path = os.path.join(snap_dir, f"intrusion_{ts}.jpg")
    cv2.imwrite(path, frame)
    return path


# =========================
# [2] XỬ LÝ CHÍNH (MAIN LOOP)
# =========================
def detect_and_draw(model: YOLO, frame, roi: Tuple[int, int, int, int]) -> Tuple[int, int]:
    """
    Mục đích:
        Chạy YOLO để phát hiện người, vẽ bbox + tâm bbox, và tính intrusion dựa trên ROI.
    Tham số:
        model: model YOLO đã load
        frame: ảnh đầu vào từ camera (sẽ bị vẽ overlay trực tiếp)
        roi: (x, y, w, h)
    Trả về:
        (persons, intrusions)
        - persons: số người detect được
        - intrusions: số người có tâm bbox nằm trong ROI
    Tác dụng phụ:
        Vẽ bbox người (xanh lá), tâm bbox (chấm xanh), ROI (vàng) lên frame.
    """
    x, y, w, h = roi

    res = model(frame, conf=CONF, imgsz=IMGSZ, verbose=False)[0]

    persons = 0
    intrusions = 0

    for box in res.boxes:
        cls = int(box.cls[0].item())
        if cls != 0:  # COCO: person = 0
            continue

        persons += 1
        x1, y1, x2, y2 = box.xyxy[0].tolist()
        cx, cy = int((x1 + x2) / 2), int((y1 + y2) / 2)

        # check intrusion bằng tâm bbox
        in_roi = (x <= cx <= x + w) and (y <= cy <= y + h)
        if in_roi:
            intrusions += 1

        # vẽ bbox + tâm
        cv2.rectangle(frame, (int(x1), int(y1)), (int(x2), int(y2)), (0, 255, 0), 2)
        cv2.circle(frame, (cx, cy), 3, (0, 255, 0), -1)

    # vẽ ROI (vùng cấm)
    cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 255, 255), 2)

    return persons, intrusions


def intrusion_state_machine(now: float,
                            intrusions: int,
                            intrusion_start: Optional[float],
                            confirmed: bool) -> Tuple[str, Optional[float], bool]:
    """
    Mục đích:
        A) Chống báo sai bằng “state machine”:
        - Nếu intrusions > 0: chuyển sang trạng thái ARMING, đếm thời gian liên tục.
        - Nếu giữ đủ HOLD_SEC: CONFIRMED (INTRUSION!)
        - Nếu intrusions == 0: reset về OK.
    Tham số:
        now: thời gian hiện tại (epoch seconds)
        intrusions: số intrusions detect ở frame hiện tại
        intrusion_start: thời điểm bắt đầu thấy intrusions liên tục (None nếu chưa)
        confirmed: đã xác nhận intrusion chưa (để tránh spam event)
    Trả về:
        (status_text, intrusion_start_new, confirmed_new)
        - status_text: "OK" / "ARMING... x.xs" / "INTRUSION!"
        - intrusion_start_new: cập nhật mốc thời gian
        - confirmed_new: cập nhật cờ xác nhận
    """
    if intrusions > 0:
        if intrusion_start is None:
            intrusion_start = now

        elapsed = now - intrusion_start
        if elapsed >= HOLD_SEC:
            return "INTRUSION!", intrusion_start, True
        else:
            remain = max(0.0, HOLD_SEC - elapsed)
            return f"ARMING... {remain:.1f}s", intrusion_start, False
    else:
        # reset khi không còn intrusion
        return "OK", None, False


# =========================
# [3] ENTRY POINT
# =========================
def main():
    """
    Mục đích:
        Chạy toàn bộ chương trình:
        1) Load YOLO
        2) Mở camera
        3) Cho chọn ROI
        4) Loop realtime:
           - detect_and_draw()
           - intrusion_state_machine() (A)
           - nếu vừa CONFIRMED lần đầu => save_snapshot() + append_event_log() (B)
    """
    os.makedirs(SNAP_DIR, exist_ok=True)
    os.makedirs(EVENT_DIR, exist_ok=True)

    model = YOLO("yolov8n.pt")  # nhẹ, tự tải lần đầu nếu chưa có
    cap = open_camera(CAM_INDEX)

    # đọc frame đầu để chọn ROI
    ok, frame = cap.read()
    if not ok:
        cap.release()
        raise RuntimeError("Không đọc được frame từ camera.")

    roi = select_roi(frame)
    if roi is None:
        cap.release()
        print("ROI cancelled. Exit.")
        return

    # trạng thái cho A) chống báo sai
    intrusion_start = None   # mốc bắt đầu intrusion liên tục
    confirmed = False        # đã confirm intrusion chưa (dùng để chỉ log 1 lần khi vừa confirm)

    while True:
        ok, frame = cap.read()
        if not ok:
            break

        persons, intrusions = detect_and_draw(model, frame, roi)

        now = time.time()
        status, intrusion_start, confirmed_now = intrusion_state_machine(
            now, intrusions, intrusion_start, confirmed
        )

        # B) Khi intrusion vừa được xác nhận lần đầu (rising edge), ta log + snapshot
        if (status == "INTRUSION!") and (confirmed is False) and (confirmed_now is True):
            snapshot_path = save_snapshot(frame, SNAP_DIR)
            event = {
                "ts_epoch": now,
                "ts_local": time.strftime("%Y-%m-%d %H:%M:%S"),
                "persons": persons,
                "roi_intrusions": intrusions,
                "roi": {"x": roi[0], "y": roi[1], "w": roi[2], "h": roi[3]},
                "snapshot": snapshot_path,
            }
            append_event_log(event, EVENT_LOG_PATH)

        confirmed = confirmed_now

        # hiển thị text trạng thái
        cv2.putText(frame, f"Persons: {persons} | ROI intrusions: {intrusions} | {status}",
                    (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 255), 2)

        cv2.imshow("Edge ROI Intrusion (press Q to quit)", frame)
        if cv2.waitKey(1) & 0xFF in (ord("q"), ord("Q")):
            break

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()