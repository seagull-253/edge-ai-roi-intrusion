import cv2

cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
if not cap.isOpened():
    cap = cv2.VideoCapture(0)

while True:
    ok, frame = cap.read()
    if not ok:
        print("No frame")
        break
    cv2.imshow("CAM TEST (press Q)", frame)
    if cv2.waitKey(1) & 0xFF in (ord('q'), ord('Q')):
        break

cap.release()
cv2.destroyAllWindows()