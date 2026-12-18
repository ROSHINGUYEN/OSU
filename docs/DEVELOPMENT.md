# Phát triển và kiểm thử

Yêu cầu Python 3.11 trở lên. Gameplay qua Win32 cần Windows; bộ test chính thức chạy trên Windows.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest -q
```

Capture màn hình là phần tùy chọn: cài `.[capture]` khi cần MSS/DXCam. Tosu là chương trình bên ngoài, không được pip cài đặt. Khởi chạy bằng `START_OSU.bat` hoặc `python run_osu.py`; launcher ưu tiên `.venv` trong repo.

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
