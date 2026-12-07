from flask import Flask, request, jsonify, send_file
import cv2
import numpy as np
import base64
import json
from collections import deque

app = Flask(__name__)

@app.route('/')
def home():
    return send_file('index.html')

@app.route('/process', methods=['POST'])
def process_image():
    try:
        # Đọc ảnh từ Request
        img_file = request.files['image']
        nparr = np.frombuffer(img_file.read(), np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            return jsonify({'error': 'Không thể đọc tệp ảnh đã tải lên.'}), 400
        h, w = img.shape[:2]
        
        # Đọc tham số gửi từ Client
        seeds = json.loads(request.form.get('seeds', '[]'))
        threshold = int(request.form.get('threshold', 30))
        output_type = request.form.get('output_type', 'transparent')
        use_filter = request.form.get('use_filter', 'false') == 'true'
        use_canny = request.form.get('use_canny', 'false') == 'true'
        segmentation_method = request.form.get('segmentation_method', 'region_growing')
        target_color = request.form.get('target_color', '#22c55e').lower()
        auto_crop = request.form.get('auto_crop', 'true') == 'true'
        
        if segmentation_method not in ('region_growing', 'color_range', 'object_extraction'):
            return jsonify({'error': 'Phương pháp phân vùng không hợp lệ.'}), 400

        if segmentation_method == 'region_growing' and len(seeds) == 0:
            return jsonify({'error': 'Cần ít nhất 1 điểm mầm!'}), 400

        if segmentation_method == 'color_range':
            try:
                if len(target_color) != 7 or not target_color.startswith('#'):
                    raise ValueError
                target_rgb = tuple(int(target_color[i:i + 2], 16) for i in (1, 3, 5))
            except ValueError:
                return jsonify({'error': 'Màu mục tiêu không hợp lệ.'}), 400

        if segmentation_method == 'object_extraction':
            try:
                object_rect = json.loads(request.form.get('object_rect', 'null'))
                x = int(object_rect['x'])
                y = int(object_rect['y'])
                rect_width = int(object_rect['width'])
                rect_height = int(object_rect['height'])
            except (TypeError, KeyError, ValueError, json.JSONDecodeError):
                return jsonify({'error': 'Hãy kéo khung bao quanh vật thể trước khi tách nền.'}), 400
            
        # 1. Lọc nhiễu Median Blur
        if use_filter:
            denoised_img = cv2.medianBlur(img, 5)
        else:
            denoised_img = img.copy()
            
        # 2. Dò biên tự động Canny Edge
        if use_canny:
            gray_for_canny = cv2.cvtColor(denoised_img, cv2.COLOR_BGR2GRAY)
            edges = cv2.Canny(gray_for_canny, 50, 150)
        else:
            edges = np.zeros((h, w), dtype=np.uint8)
            
        # 3. Kết hợp Canny Edge và nét vẽ tay (Blocker)
        blocker_file = request.files.get('blocker')
        if blocker_file:
            bnparr = np.frombuffer(blocker_file.read(), np.uint8)
            user_blocker = cv2.imdecode(bnparr, cv2.IMREAD_GRAYSCALE)
            _, user_blocker = cv2.threshold(user_blocker, 1, 255, cv2.THRESH_BINARY)
            if user_blocker.shape[:2] != (h, w):
                user_blocker = cv2.resize(user_blocker, (w, h))
        else:
            user_blocker = np.zeros((h, w), dtype=np.uint8)
            
        final_blocker = cv2.bitwise_or(user_blocker, edges)
        
        # 4. Chuyển sang HSV và khởi tạo BFS Region Growing
        working_img = cv2.cvtColor(denoised_img, cv2.COLOR_BGR2HSV).astype(np.int32)
        segmented_mask = np.zeros((h, w), dtype=np.uint8)
        visited = np.zeros((h, w), dtype=bool)
        
        # Khóa biên không cho loang qua
        visited[final_blocker == 255] = True
        
        seed_colors = []
        if segmentation_method == 'region_growing':
            queue = deque()
            for s in seeds:
                x, y = s['x'], s['y']
                if 0 <= x < w and 0 <= y < h:
                    queue.append((x, y))
                    visited[y, x] = True
                    segmented_mask[y, x] = 255
                    seed_colors.append(working_img[y, x])

            # 5a. Thuật toán loang 8 điểm lân cận từ các điểm mầm.
            dirs = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]
            while queue:
                x, y = queue.popleft()
                for dx, dy in dirs:
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < w and 0 <= ny < h and not visited[ny, nx]:
                        curr_val = working_img[ny, nx]
                        # Tính khoảng cách Euclidean trong không gian HSV.
                        match = any(np.linalg.norm(curr_val - s_col) <= threshold for s_col in seed_colors)
                        if match:
                            segmented_mask[ny, nx] = 255
                            queue.append((nx, ny))
                        visited[ny, nx] = True
        elif segmentation_method == 'color_range':
            # 5b. Phân vùng toàn ảnh theo màu mục tiêu. Hue được tính vòng tròn
            # (0 và 179 là gần nhau) để màu đỏ ở hai đầu thang HSV vẫn khớp nhau.
            r, g, b = target_rgb
            target_hsv = cv2.cvtColor(
                np.uint8([[[b, g, r]]]), cv2.COLOR_BGR2HSV
            )[0, 0].astype(np.int32)
            hue_difference = np.abs(working_img[:, :, 0] - target_hsv[0])
            hue_difference = np.minimum(hue_difference, 180 - hue_difference)
            saturation_difference = working_img[:, :, 1] - target_hsv[1]
            value_difference = working_img[:, :, 2] - target_hsv[2]
            color_distance = np.sqrt(
                hue_difference ** 2 + saturation_difference ** 2 + value_difference ** 2
            )
            color_match = color_distance <= threshold
            segmented_mask[np.logical_and(color_match, final_blocker == 0)] = 255
        else:
            # 5c. GrabCut tách tiền cảnh từ khung do người dùng khoanh.
            # Chừa viền 1 px để GrabCut luôn có mẫu nền ngoài khung.
            left = max(1, min(x, w - 2))
            top = max(1, min(y, h - 2))
            right = max(left + 1, min(x + rect_width, w - 1))
            bottom = max(top + 1, min(y + rect_height, h - 1))
            grabcut_rect = (left, top, right - left, bottom - top)
            if grabcut_rect[2] < 2 or grabcut_rect[3] < 2:
                return jsonify({'error': 'Khung chọn vật thể quá nhỏ. Vui lòng kéo khung lớn hơn.'}), 400

            grabcut_mask = np.zeros((h, w), np.uint8)
            background_model = np.zeros((1, 65), np.float64)
            foreground_model = np.zeros((1, 65), np.float64)
            cv2.grabCut(
                denoised_img, grabcut_mask, grabcut_rect,
                background_model, foreground_model, 5, cv2.GC_INIT_WITH_RECT
            )
            is_foreground = np.logical_or(
                grabcut_mask == cv2.GC_FGD,
                grabcut_mask == cv2.GC_PR_FGD
            )
            segmented_mask[is_foreground] = 255
            # Nét chặn tay được xem là nền chắc chắn trong chế độ tách vật thể.
            # Không loại biên Canny để tránh làm mòn viền của vật thể đã tách.
            segmented_mask[user_blocker == 255] = 0
                    
        # 6. Hậu xử lý hình thái học (Morphological Closing) lấp lỗ hổng
        segmented_mask = cv2.morphologyEx(segmented_mask, cv2.MORPH_CLOSE, np.ones((5,5), np.uint8))
        
        # 7. Thống kê điểm ảnh kết quả.
        area = int(np.count_nonzero(segmented_mask))
        total_pixels = h * w
        percent = round((area / total_pixels) * 100, 2) if total_pixels > 0 else 0
        background_pixels = total_pixels - area
        blocked_pixels = int(np.count_nonzero(final_blocker))

        # Khung bao của vùng được phân đoạn, dùng để hiển thị thông số vị trí.
        ys, xs = np.where(segmented_mask == 255)
        if len(xs):
            bounding_box = {
                'x_min': int(xs.min()),
                'y_min': int(ys.min()),
                'x_max': int(xs.max()),
                'y_max': int(ys.max()),
                'width': int(xs.max() - xs.min() + 1),
                'height': int(ys.max() - ys.min() + 1)
            }
        else:
            bounding_box = None

        # 8. Bo sát vật thể: chỉ cắt vùng xuất theo khung bao nhỏ nhất của
        # tiền cảnh; các số liệu vẫn được tính theo ảnh gốc để dễ đối chiếu.
        render_img = denoised_img
        render_mask = segmented_mask
        crop_box = None
        if segmentation_method == 'object_extraction' and auto_crop and bounding_box:
            crop_box = {
                'x': bounding_box['x_min'],
                'y': bounding_box['y_min'],
                'width': bounding_box['width'],
                'height': bounding_box['height']
            }
            x0, y0 = crop_box['x'], crop_box['y']
            x1, y1 = x0 + crop_box['width'], y0 + crop_box['height']
            render_img = denoised_img[y0:y1, x0:x1]
            render_mask = segmented_mask[y0:y1, x0:x1]

        result_height, result_width = render_img.shape[:2]

        # 9. Render đầu ra theo cấu hình người dùng.
        if segmentation_method == 'object_extraction':
            output_type = 'transparent'

        if output_type == 'transparent':
            b, g, r = cv2.split(render_img)
            result = cv2.merge([b, g, r, render_mask])
        elif output_type == 'highlight':
            result = render_img.copy()
            highlight = np.zeros_like(render_img, dtype=np.uint8)
            highlight[:] = (0, 0, 255) # Phủ màu đỏ
            mask_bool = render_mask == 255
            result[mask_bool] = cv2.addWeighted(render_img[mask_bool], 0.5, highlight[mask_bool], 0.5, 0)
        else:
            dark_background = (render_img * 0.2).astype(np.uint8)
            result = np.where(render_mask[:, :, None] == 255, render_img, dark_background)
        
        # Trả về kết quả dạng Base64
        _, buffer = cv2.imencode('.png', result)
        img_base64 = base64.b64encode(buffer).decode('utf-8')
        
        return jsonify({
            'image': img_base64,
            'stats': {
                # Giữ lại tên cũ để tương thích với thanh thống kê hiện tại.
                'area': area,
                'percent': percent,
                'image_width': w,
                'image_height': h,
                'total_pixels': total_pixels,
                'selected_pixels': area,
                'background_pixels': background_pixels,
                'seed_count': len(seed_colors),
                'blocked_pixels': blocked_pixels,
                'bounding_box': bounding_box,
                'segmentation_method': segmentation_method,
                'target_color': target_color if segmentation_method == 'color_range' else None,
                'threshold': threshold,
                'auto_crop': auto_crop if segmentation_method == 'object_extraction' else None,
                'crop_box': crop_box,
                'result_width': result_width,
                'result_height': result_height,
                'object_rect': {
                    'x': int(left),
                    'y': int(top),
                    'width': int(right - left),
                    'height': int(bottom - top)
                } if segmentation_method == 'object_extraction' else None
            }
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

if __name__ == '__main__':
    print("Server running at: http://127.0.0.1:5000")
    app.run(debug=True, port=5000, host='0.0.0.0')
