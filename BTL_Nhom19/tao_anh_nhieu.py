import cv2
import numpy as np

# 1. Tạo ảnh nền đen kích thước 500x500
img = np.zeros((500, 500, 3), dtype=np.uint8)

# 2. Vẽ 2 vật thể có màu sắc rõ ràng để test Region Growing
# Hình tròn màu Đỏ
cv2.circle(img, (150, 250), 100, (0, 0, 255), -1) 
# Hình vuông màu Xanh lá
cv2.rectangle(img, (300, 150), (450, 350), (0, 255, 0), -1) 

# 3. Rắc NHIỄU MUỐI TIÊU (Salt & Pepper)
# Tạo ma trận ngẫu nhiên từ 0 đến 100
noise = np.random.randint(0, 100, (500, 500))

# Nếu giá trị < 4 thì biến thành hạt nhiễu Trắng (Muối)
img[noise < 4] = [255, 255, 255] 
# Nếu giá trị > 96 thì biến thành hạt nhiễu Đen (Tiêu)
img[noise > 96] = [0, 0, 0]      

# 4. Xuất ảnh ra file
cv2.imwrite('anh_nhieu_test.png', img)
print("Test image created: anh_nhieu_test.png")