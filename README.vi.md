# Smart IR Hub

[English](README.md) · **Tiếng Việt**

Điều khiển thiết bị hồng ngoại từ Home Assistant, và cập nhật trạng thái theo nút bạn bấm trên
remote thật.

![Trang Smart IR Hub](docs/images/panel.png)

*Ảnh dùng thiết bị mẫu.*

## Tiến độ

"Chưa thử thật" nghĩa là mới qua test giả lập, chưa chạy với thiết bị thật.

| Trạng thái | Tính năng |
|---|---|
| Xong | Điều hoà, quạt, TV từ kho mã đi kèm; thử trước khi lưu |
| Xong | Trạng thái đổi theo remote thật; nút chỉnh cho quạt đảo bật/tắt |
| Xong | Nút remote quạt dạng nút bấm và chế độ; tiếng Anh và tiếng Việt; icon |
| Xong, chưa thử thật | Đèn, công tắc, màn chiếu và rèm |
| Xong, chưa thử thật | Máy chiếu, loa, ampli, đầu thu, đầu đĩa và loại khác |
| Xong, chưa thử thật | Thiết bị khác: học nút từ remote |
| Xong, chưa thử thật | Tìm bộ mã bằng cách bấm remote |
| Xong, chưa thử thật | Kho online (Flipper-IRDB) gộp vào danh sách hãng; thêm được nguồn |
| Xong, chưa thử thật | Điều hoà theo giao thức: Coolix, Fujitsu, Gree, LG, Midea, Panasonic, Samsung |
| Xong, chưa thử thật | Dán hoặc nhập mã: Pronto, Broadlink, raw, Flipper .ir, SmartIR .json; xuất cấu hình |
| Xong, chưa thử thật | Đầu phát Broadlink, Zigbee2MQTT và Tuya (cloud, LocalTuya, Tuya Local) |
| Xong, chưa thử thật | RF: học từ đầu thu hoặc dán file Flipper .sub RAW; phát |
| Xong, chưa thử thật | Cảm biến công suất hoặc bật/tắt để chỉnh trạng thái; hẹn giờ tắt |
| Xong, chưa thử thật | **Cấu hình lại** thiết bị; mọi nút remote phát sự kiện |
| Xong, chưa thử thật | Trang ở thanh bên và thẻ dashboard |
| Chưa | Xác nhận đồng bộ điều hoà và TV trên thiết bị thật |

## Tính năng

- **Thêm theo hãng:** mã đi kèm và tệp trên mạng nằm chung một danh sách (🌐 là trên mạng). Điều hoà, quạt, TV, đèn còn tìm được bằng cách bấm remote.
- **Tệp trên mạng cho gì:** TV, máy chiếu, loa, ampli, đầu thu, đầu đĩa, đèn có entity điều khiển (nếu tên nút cho phép) và các nút bấm. Điều hoà, quạt và thiết bị khác chỉ có nút bấm.
- **Công tắc, màn chiếu, rèm:** chọn tệp theo hãng, hoặc học nút (bật/tắt, hay mở/đóng/dừng).
- **Thiết bị khác:** thêm thiết bị, bấm **Cấu hình**, rồi học từng nút. Entity sự kiện báo khi bạn bấm remote thật.
- **Thêm nguồn:** ở bước chọn hãng, thêm kho GitHub chứa tệp Flipper `.ir`. Kho online có sẵn là [Flipper-IRDB](https://github.com/Lucaslhm/Flipper-IRDB).
- **Trang quản lý:** mục *Smart IR Hub* ở thanh bên (chỉ admin) hiện mọi thiết bị như remote (mũi tên và OK của TV xếp hình chữ thập), lọc theo phòng, có học lệnh, dán mã, đổi tên, xoá, xuất. Nút **Nguồn mã** liệt kê các nguồn, thêm hoặc xoá kho GitHub.
- **Thẻ dashboard:** thêm thẻ, chọn *Smart IR Hub remote*.

## Yêu cầu

- Home Assistant 2026.8 trở lên, có integration cung cấp entity `infrared`
  (ví dụ `ir_rf_proxy` của ESPHome).

## Cài đặt

[![Mở trong HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=thanhnhu&repository=ha-smart-ir-hub&category=integration)

1. Trong HACS, mở ⋮ → **Custom repositories**, thêm `https://github.com/thanhnhu/ha-smart-ir-hub`
   loại **Integration**, rồi tải **Smart IR Hub**.
   Không dùng HACS thì chép `custom_components/smart_ir_hub` vào `config/custom_components`.
2. Khởi động lại Home Assistant.
3. Vào *Cài đặt → Thiết bị & dịch vụ*, thêm **Smart IR Hub**, mỗi thiết bị một lần. Sau thiết bị đầu
   tiên, trang *Smart IR Hub* hiện ở thanh bên và có nút **Thêm thiết bị** riêng.

Ngôn ngữ đi theo hồ sơ Home Assistant, mặc định là tiếng Anh.

## Giới hạn khi đồng bộ với remote

Thiết bị không phản hồi lại. Home Assistant chỉ biết những gì đầu thu nghe được: nút bấm ngay
trên máy, hoặc lần bấm đầu thu bỏ lỡ, sẽ không thấy. Quạt chỉ có một nút xoay vòng tốc độ được
theo dõi bằng cách đếm, nên lỡ một lần là lệch. Nếu bật/tắt bị ngược, bấm **Chỉnh lại bật/tắt** trên trang thiết bị.

Với điều hoà, nên đặt `idle: 50ms` cho `remote_receiver` của ESPHome để một lần bấm không bị
cắt thành nhiều mảnh.

## Gỡ lỗi

Vào trang integration Smart IR Hub, chọn **Bật ghi nhật ký gỡ lỗi**, bấm remote, rồi tắt để tải file
log. Log ghi tín hiệu thu được và mã khớp với nó.

## Nguồn

Kho mã trong `custom_components/smart_ir_hub/codes` lấy từ
[AR Smart IR](https://github.com/marsh4200/ar_smart_ir) (MIT, xem
[licenses/AR_SMART_IR.txt](licenses/AR_SMART_IR.txt)), vốn dựa trên bộ mã của
[SmartIR](https://github.com/smartHomeHub/SmartIR). Ý tưởng đồng bộ hai chiều tham khảo
[HAIR](https://github.com/DAB-LABS/HAIR), không dùng lại code.
