# Hiệu chỉnh bộ sinh IMU với 6 người và kiểm thử trên 4 người

Chạy PowerShell ở thư mục chứa `datagen`. Cần Python 3.10 trở lên, NumPy và SciPy.

```powershell
Set-Location C:\HUST\BME2\cervical_IMU\cervical_IMU-main\head_angle_core_2_1
python -m datagen.calibrate preview --out data/preview_01 --paired
```

Mỗi lần chạy dùng một thư mục đầu ra mới hoặc trống. Lệnh trên chỉ khảo sát nhóm hiệu chỉnh.
Kết quả chạy thử đầu tiên đã ở `C:\HUST\BME2\output\imu_preview`.

## Chuẩn bị dữ liệu

Danh sách mẫu ở [split_6_4.csv](split_6_4.csv). Nhóm fit gồm Dương, Khánh, Trang, Việt, Dũng và Huy.
P07 đến P10 là mã dự kiến cho bốn người mới thuộc nhóm test. Chốt danh sách trước khi chạy fit.
Dùng cùng một mã cho mọi phiên của một người. Có thể thêm dòng cho các lần đo lặp, ví dụ phiên
`Dương_pitch_02` với subject là `Dương`. Mỗi người cần cả hai trục, mỗi phiên chỉ dùng một trục quang học.

Mặc định chương trình tìm hai tệp cùng tên trong `C:\HUST\BME2\dataset`. Có thể đổi gốc bằng `--data`.

- `IMU/<session>.csv` cần timestamp_s theo giây và rel_pitch_deg hoặc rel_roll_deg ở 50 Hz.
- `<session>.csv` cần Time theo giây và angle_deg theo độ hoặc các cặp X/Y của Kinovea như bản ghi hiện có.
  Pitch dùng hướng từ điểm 1 đến 3 của AngleToVertical 1. Roll dùng góc có dấu từ OA đến OB của Angle 1.
  Các góc được tháo vòng ±180°. Đọc được cả dấu phẩy thập phân với dấu chấm phẩy phân cột.
- Kiểm tra marker và mặt phẳng quay. Nếu thân chuyển động, cần góc đầu **so với thân**.
  Một đường đo so với phương thẳng đứng không tự loại được chuyển động thân.
  Khi cần, tính trước góc tương đối rồi dùng cột angle_deg. Phiên lệch mặt phẳng hoặc mất marker cần xử lý lại.

## Xác nhận đồng bộ

Chạy preview trước. Tệp `audit.csv` liệt kê từng phiên, độ trễ đề xuất, hệ số tương quan, khoảng trống IMU lớn nhất,
số mẫu giao và MAE. Các chuỗi dùng được nằm ở `aligned/`. Thời gian elapsed_s tính từ mẫu đầu của phần giao.
Có thể dùng `split_draft.csv` làm bản nháp cho danh sách chính thức. Bản nháp giữ verified bằng 0 cho mốc tự tìm.
Sao chép bản nháp thành `data/confirmed.csv` rồi điền và kiểm tra từng phiên.

| Cột | Cách ghi |
|---|---|
| subject, role | Mã người và nhóm fit hoặc test. Không đưa cùng một người vào hai nhóm |
| axis, session | pitch hoặc roll và tên tệp không gồm đuôi .csv |
| offset_s | Thời gian sự kiện trên IMU trừ thời gian cùng sự kiện trên video, tính từ **mẫu đầu từng tệp** |
| sign | 1 hoặc -1 để quy ước chiều dương giống IMU |
| zero_deg | Giá trị góc quang học ở tư thế trung tính, trước khi nhân sign và cùng nhánh góc đã tháo vòng |
| verified | Đặt 1 khi đã xác nhận đồng bộ, dấu, mốc 0 và phép đo cùng góc tương đối |

Ví dụ sự kiện ở giây 3,2 kể từ đầu IMU và giây 2,7 kể từ đầu video cho offset_s = 0.5.
Chương trình lấy t_video + offset_s trên trục thời gian IMU và góc tham chiếu bằng sign × (angle_deg − zero_deg).
Ghi số thập phân bằng dấu chấm trong tệp chia nhóm, lưu UTF-8.

Chế độ thử tìm tương quan cao nhất trong ±10 s và lấy trung vị 0,5 s đầu video làm mốc trung tính dự kiến.
Chuyển động lặp có thể làm chọn nhầm chu kỳ. Phép tìm này cũng có thể xóa độ trễ cần học.
Kiểm tra sự kiện đồng bộ đầu và cuối phiên. Nếu có trôi đồng hồ, sửa thang thời gian từ các mốc độc lập trước.
Đối với nhóm test, dùng mốc độc lập, không tối ưu thời gian theo sai số cần đánh giá.
Bộ đọc lọc quang học 6 Hz hai chiều rồi nội suy tại timestamp IMU thực trong phần giao.
Điểm mất ở IMU không được điền thêm. Dữ liệu video bị trống trên 0,1 s sẽ bị từ chối.
Ngưỡng tương quan 0,8 và tối thiểu 200 mẫu giao là kiểm tra kỹ thuật ban đầu, không chứng minh độ chính xác.

## Chạy chính thức

```powershell
python -m datagen.calibrate fit --split data/confirmed.csv --out data/fit_01
python -m datagen.calibrate generate --split data/confirmed.csv --profile data/fit_01/profile.json --out data/train_01 --subjects 100 --seq 5 --seconds 120 --seed 42
python -m datagen.calibrate evaluate --split data/confirmed.csv --profile data/fit_01/profile.json --out data/test_01 --repeats 3 --seed 42
```

1. **fit** chỉ đọc bản ghi của sáu người. Có thể để trống thông số đồng bộ của nhóm test đến bước evaluate.
   Phiên thiếu, chưa xác nhận hoặc không đạt kiểm tra sẽ được ghi vào audit.csv và chặn xuất hồ sơ chính thức.
2. **generate** chỉ cần hồ sơ và danh sách nhóm. Cấu hình trên sinh 500 phiên, tương đương 3 triệu mốc trước
   khi mô phỏng rơi mẫu và loại 150 mẫu hiệu chuẩn đầu mỗi phiên. Có thể chạy nhỏ với
   `--subjects 3 --seq 1 --seconds 30`. Thêm `--paired` để lấy theta_base_noSTA làm đối chứng.
   Dữ liệu đưa vào huấn luyện nằm ở `data/train_01/syn`, cùng cấu trúc NPZ với run17.
   Tệp run17/train.py cũ vẫn trỏ vào run17/syn. Chọn đúng thư mục mới khi huấn luyện.
   Kiểm tra quality.csv trước khi dùng, n_clipped đếm các thành phần đo vượt dải trước khi kẹp.
   valid chỉ xác nhận có nhãn hữu hạn sau hiệu chuẩn, không bảo đảm phiên đạt chất lượng.
3. **evaluate** chỉ đọc bản ghi bốn người còn lại. Từng quỹ đạo quang học được phát lại với các seed khác nhau
   để so sánh sai số mô phỏng với sai số thật trong cùng điều kiện chuyển động. Không ghi quỹ đạo test vào tập sinh.
   comparison.csv báo cáo bias, MAE, RMSE, P95 của trị tuyệt đối và chênh lệch mô phỏng trừ thực, đơn vị độ.
   Chọn phase=all để xem toàn phiên. positive và negative chia theo vận tốc trên +5 hoặc dưới −5 độ/s,
   slow bao gồm phần còn lại. Đây là kiểm thử bộ sinh. Đánh giá AI trên người thật là bước riêng.
   Không dùng kết quả của bốn người để chỉnh hệ số. Nếu cần chọn mô hình, dùng kiểm tra chéo trong sáu người fit.

## Ý nghĩa và giới hạn

Với mỗi trục, phát lại góc quang học qua mô hình IMU lý tưởng và bộ lọc golden để ước tính sai số nền.
Đại lượng khớp là góc IMU thật trừ góc IMU lý tưởng sau lọc.
Hồi quy bền vững ước lượng thành phần có dấu theo góc/60 và vận tốc/150, cân tổng trọng số theo người.
Độ lệch chuẩn phần dư được ước lượng theo độ lớn góc và tốc độ bằng bình phương tối thiểu không âm.
Tần số cắt được xấp xỉ từ độ trễ tự tương quan giảm còn 0,5, giới hạn trong 0,15–5 Hz.
Khi sinh, giới hạn đặc trưng và độ lớn sai lệch tại phân vị 99,5% quan sát, làm mượt ở 6 Hz,
rồi đưa sai lệch quay vào IMU đầu trước khi tính gia tốc và gyro. Nhãn delta = theta_ref − theta_base
được tính lại từ golden. Không cộng thêm mô hình STA mặc định.

Đây là mô hình sai lệch góc tương đương. Nó chưa phân tách được STA đầu, STA thân, sai số quang học,
sai lệch lắp đặt hay thành phần nhiễu điện tử. Việc giữ nhiễu IMU mặc định có thể làm tăng phương sai tổng.
Hai trục được khớp riêng, chưa kiểm chứng chuyển động phối hợp. Hệ số BMI không được dùng trong chế độ này.
Chạy `python tests/test_calibrate.py -v` để kiểm tra quy trình bằng dữ liệu giả lập có quy luật biết trước.
