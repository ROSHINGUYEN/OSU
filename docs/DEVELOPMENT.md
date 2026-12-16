# Phát triển và xác minh offline

Yêu cầu Python 3.11 trở lên. Lệnh bên dưới thực hiện tính toán hoặc đọc tệp đã chỉ định; không khởi chạy game, không gửi thao tác vào game. Chạy từ thư mục repo:

```powershell
python -B -m src.gameplay.osu.cli simulate --notes 20 --seed 17 -o demo.jsonl
python -B -m src.gameplay.osu.cli replay demo.jsonl -o replay.json
python -B -m src.gameplay.osu.cli coach replay.json
python -B -m src.gameplay.osu.evaluation.aim_preview --demo
python -B -m src.gameplay.osu.observation --read-only
```

- `simulate` dùng dữ liệu tổng hợp; `benchmark` đo chi phí tạo mô phỏng, không đo thiết bị/độ trễ khi chơi. Tùy chọn `--interval-ms` và `--jump-distance-osu` cho thông số mô phỏng, không phải dữ liệu con trỏ thật.
- `replay` đọc telemetry JSONL, không đọc tệp osu! `.osr`. `coach` không suy đoán từ mô phỏng và chỉ so lượt có dữ liệu phù hợp.
- `aim_preview` so tọa độ mẫu; AI/RX là nhãn fixture, không phải kết quả từ game hoặc mô hình thật.
- `observation --read-only --snapshot snapshot.json` đọc một export cục bộ (tối đa 4096 byte), không dùng game/Tosu, không ghi lịch sử. Dạng tệp: `{"schema_version":1,"captured_at":"2026-12-16T10:00:00Z","is_playing":false}`. Cần thời gian UTC không nằm trong tương lai; quá 5 giây trả `stale`. Không có tệp đầu vào thì trả `unavailable`. Mọi kết quả có `live_connection:false` và `verified:false`. Ví dụ ngày giờ ở đây cố tình là tĩnh.
- Thay đổi Alt+Tab chỉ loại bỏ thao tác tự kéo cửa sổ game và chặn thao tác khi không ở cửa sổ mục tiêu. Không khẳng định kiểm thử trên phiên game thật.
