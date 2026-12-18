# Phát triển và kiểm thử

Yêu cầu Python 3.11 trở lên. Gameplay qua Win32 cần Windows; bộ test chính thức chạy trên Windows.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest -q
```

Capture màn hình là phần tùy chọn: cài `.[capture]` khi cần MSS/DXCam. Tosu là chương trình bên ngoài, không được pip cài đặt. Khởi chạy bằng `START_OSU.bat` hoặc `python run_osu.py`; launcher ưu tiên `.venv` trong repo.

## Phân tích offline bằng CLI

Sau khi cài dự án vào môi trường ảo, dùng lệnh `shiori-osu` trong thư mục Scripts của môi trường đó. Các lệnh bên dưới chạy độc lập với game, Tosu và thiết bị nhập. Có thể dùng `python -m src.gameplay.osu.cli` thay cho lệnh đã cài.

```powershell
$cli = ".\.venv\Scripts\shiori-osu.exe"
& $cli --help
& $cli simulate --seed 17 --notes 100 -o session.jsonl
& $cli benchmark --runs 5 --notes 100
& $cli replay .\session.jsonl -o report.json
& $cli coach .\report.json
```

- `simulate` tạo dữ liệu tổng hợp có nhãn. Đuôi `.jsonl` xuất từng sự kiện để `replay` đọc lại. Ví dụ trên sẽ không tạo gợi ý luyện tập từ phiên mô phỏng. Đặt `--miss-rate` và `--missing-rate` trong khoảng 0–1 để phân biệt đánh trượt với thiếu dữ liệu. Dùng `--interrupt-at` để kết thúc sớm. `benchmark` đo thời gian mô phỏng trên máy hiện tại.
- `replay` đọc telemetry JSONL cục bộ. Định dạng replay nhị phân `.osr` chưa được hỗ trợ.
- `coach` nhận bản tóm tắt JSON của một lượt chơi hoặc báo cáo `replay` có đúng một phiên. Tham số `--previous` là tùy chọn. Chỉ so sánh khi hai phiên có dữ liệu tương thích.
- Lệnh ghi JSON ra stdout. `-o` tạo tệp UTF-8 mới, từ chối ghi đè. Đầu vào không hợp lệ trả mã thoát 2.

### Kiểm tra snapshot Observe

Chạy từ gốc repo. Lệnh đọc từng snapshot cục bộ, không mở game, không gọi Tosu và không ghi dữ liệu ứng dụng.

```powershell
python -B -m src.gameplay.osu.observation --read-only
python -B -m src.gameplay.osu.observation --read-only --snapshot .\snapshot.json
```

Dùng tệp `.json` cục bộ UTF-8, tối đa 4.096 byte, có đủ và chỉ có ba trường sau. Thay `captured_at` bằng thời điểm UTC thực sự chụp, không phải thời điểm mở lại tệp.

```json
{"schema_version":1,"captured_at":"2026-12-16T12:00:00Z","is_playing":false}
```

Kết quả JSON: `fresh` nếu tệp hợp lệ và không quá 5 giây tính từ `captured_at`, `stale` nếu quá hạn, `invalid` nếu sai định dạng hoặc thời gian ở tương lai, `unavailable` nếu không chỉ định tệp hoặc tệp không đọc được. Mã thoát 0 là đã tạo báo cáo, không có nghĩa là dữ liệu sẵn sàng; lỗi cách gọi trả mã 2. `live_connection` và `verified` luôn là `false`. Chỉ `fresh` trả lại giá trị `is_playing` từ tệp, không xác nhận trạng thái game. `--snapshot` yêu cầu `--read-only`; không dùng chung với `--manual`. Cách chạy Observe hiện có giữ nguyên.

### Kiểm tra gói wheel trước khi phát hành

Chạy `python tests/wheel_smoke.py` từ thư mục dự án với Python 3.11+, pip 22.3+ và setuptools 75+ có sẵn. Script dùng bản sao source tạm để build wheel với `--no-build-isolation`, cài gói bằng `--no-index --no-deps` trong môi trường ảo mới và chạy CLI từ ngoài repo. Bài kiểm tra này chỉ xác nhận luồng offline và sự có mặt của template dashboard. Ứng dụng thời gian thực vẫn cần các dependency trong `pyproject.toml` và Windows.

## Cấu trúc

| Đường dẫn | Vai trò |
| --- | --- |
| `src/gameplay/osu/beatmap`, `math` | Đọc beatmap, tính đường cong |
| `brains`, `planning`, `world` | Lập lịch và theo dõi đối tượng |
| `input`, `timing` | Thực thi input và hiệu chỉnh timing |
| `evaluation` | Feedback, memory, telemetry |
| `perception`, `integrations` | Tọa độ cửa sổ và kết nối Tosu |
| `api/templates/dashboard.html` | Giao diện dashboard |
| `tests/osu/unit`, `integration`, `soak` | Test đơn vị, mô phỏng và chạy bền |
| `data` | Dữ liệu runtime cục bộ, không theo dõi bằng Git |

Repo không còn mở rộng namespace `src` sang Project_AI. Các bridge Minecraft/multi-game được loại khỏi repo; dùng công cụ tại dự án games_companion tương ứng nếu cần. `scripts/run_osu_standalone.py` chuyển tới launcher chính, tránh duy trì hai bản triển khai khác nhau. VTS hiện là bridge vô hiệu hóa; test xác nhận hợp đồng no-op.

## Dữ liệu và test chạy bền

`OSU_DATA_DIR` chọn thư mục lưu memory, policy, telemetry và debug. Nếu dùng đường dẫn tương đối, thư mục được tính từ gốc dự án. Khi cài wheel, nên đặt biến này vào thư mục có quyền ghi của người dùng.

Pytest đặt dữ liệu vào thư mục tạm ngay trước khi import ứng dụng, đồng thời phục hồi các override property sau mỗi test. Test không dùng dữ liệu học từ phiên chơi thật.

```powershell
$env:OSU_SOAK_SECONDS = "120"
python -m pytest tests/osu/soak -q -s --junitxml=.cache/soak-results.xml
Remove-Item Env:OSU_SOAK_SECONDS
```

Soak test mặc định kiểm tra ít nhất 10.000 cú bấm với backend giả lập; biến trên đặt thêm thời gian tối thiểu. Test kiểm tra vị trí trước down edge, hàng đợi, nhả phím và retention khi đổi phiên. Đây là mô phỏng xác định, không chứng minh accuracy trên game thật.

Khi điều tra click trượt trong game, đối chiếu beatmap, mod, kích thước client, timing/hit error và trạng thái Tosu. Sửa hiện tại kiểm tra lại vị trí mục tiêu trước cú bấm do planner tạo ra; nếu backend không rê được chuột thì cú bấm bị từ chối. Chế độ ngắm tay và khóa cursor của slider vẫn được kiểm thử.
