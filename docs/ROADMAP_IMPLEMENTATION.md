# Shiori osu! Player · Lộ trình triển khai

**Rà soát 16/12/2026 · Windows · nhánh `main` · HEAD gốc `2f5c84a` · phiên bản khai báo `1.0.0`.** Cây làm việc có thay đổi chưa commit. HEAD không đại diện cho toàn bộ mã đang kiểm tra.

Mục tiêu gần nhất: người chơi osu!standard xem lại một lượt và biết số liệu nào đáng tin. Chỉ chọn đoạn luyện lặp lại khi có hai lượt đối chiếu được đến từng nốt. Ưu tiên độ đúng của thời điểm và nguồn dữ liệu trước khi thêm biểu đồ. Xem [định hướng sản phẩm](../ROADMAP.md), [README](../README.md) và [cách cài, chạy CLI, kiểm thử](DEVELOPMENT.md).

## Bằng chứng và giới hạn

- **Lịch sử, không phải kết quả của bản sửa này:** bản rà soát đầu ghi 348 test đạt trong 11,17 giây và Ruff đạt; lần cập nhật tiếp theo báo 379 test đạt trong 6,68 giây và Ruff đạt. Không cộng hai số này. Không dùng kết quả cũ để nghiệm thu mã mới.
- **Bản P2 đầu tiên:** sau khi sửa `evaluation/coaching.py` và thêm [test đoạn luyện](../tests/osu/unit/test_practice_sections.py), 80 test tập trung đạt và Ruff đạt trên phạm vi thay đổi. Kiểm tra chéo trước khi siết điều kiện đầu vào: 113 test đạt trong 3,17 giây.
- **Sau khi siết điều kiện đầu vào:** SHA-256 rút gọn `2cbfd47c` (coaching), `11733a27` (test). Nhóm triển khai: 95 test đạt, Ruff đạt trên phạm vi thay đổi. Kiểm tra chéo: **128 test tập trung thuộc 7 mô-đun đạt trong 1,23 giây** trên cùng bản mã. `python -B tests/wheel_smoke.py` đạt khi chạy lại với đúng hai mã SHA trên (CLI offline và template, không phải dashboard chạy thực). HEAD và 99 mục đã stage không đổi. Đây không phải kết quả toàn bộ suite. Các lượt kiểm thử có phần trùng nhau, không cộng số test.
- **Chưa nghiệm thu phát hành:** chưa có bằng chứng cho cả ma trận CI Windows trên đúng bản sửa, phiên chơi thật với Tosu, hay CPU/RAM/độ trễ p95 lúc chạy thực. Mô phỏng không chứng minh độ chính xác trong game, độ trễ 0 ms hay an toàn tài khoản.

Đường dẫn mã dưới đây tính từ `src/gameplay/osu/`. “Có mã” không đồng nghĩa với đã phát hành.

| Mốc | Đã có trong source | Điều kiện còn lại |
| --- | --- | --- |
| P0 · Nguồn và vòng đời | `Observer`, kiểm tra nguồn, tách retry, test mất kết nối và lưu lại khi ghi lỗi. | Kiểm đủ chuỗi pause/retry/đổi bài/thoát; tách số liệu thiếu khỏi số 0. Xác nhận chế độ chỉ quan sát không tạo input hoặc lấy focus. |
| P1a · Đọc telemetry | `evaluation/replay_report.py` đọc JSONL schema 2, tách phiên, kiểm tra sai lệch với tổng kết và báo số mẫu thiếu. | Giữ kiểm thử dữ liệu hỏng, phiên dang dở, hai phiên xen kẽ và đọc lặp. Không suy thời điểm nốt từ tổng số hit. |
| P1b · Ghép theo nốt | Báo cáo JSONL có timeline khi nguồn cung cấp vị trí. | **Chưa hỗ trợ tệp nhị phân `.osr`.** Import là việc riêng; cần dữ liệu tham chiếu và đối chiếu hash, mode, mods, tốc độ trước khi ghép. |
| P2 · Coaching | `evaluation/coaching.py` có thống kê, gợi ý và so sánh với lượt tương thích gần nhất. | Đã thêm logic chọn tối đa 3 đoạn luyện từ hai replay JSONL khớp nhau. Từ phiên quan sát thường đến dashboard vẫn chưa hoàn tất. |
| P3 · Mô phỏng | `offline_simulation.py` có seed, phân biệt miss với thiếu mẫu, dừng sớm và benchmark. | Mở rộng kịch bản mất kết nối, retry và dữ liệu thiếu. Đối chiếu báo cáo từ CLI và API, không làm đổi lịch sử thật. |
| P4 · Dashboard, đóng gói | Có API coaching/mô phỏng, kiểm thử ẩn coaching khi đang chơi, smoke test wheel và [workflow Windows](../.github/workflows/tests.yml). | Nghiệm thu giao diện, phụ thuộc khi khởi chạy thực và ma trận Python 3.11/3.12 có soak 120 giây trên CI. Định nghĩa workflow không phải log chạy. |

## Thứ tự làm và điều kiện nghiệm thu

### 1. Giữ dữ liệu đáng tin (P0 → P1a)

- Dùng dữ liệu giả: A → pause → tiếp tục → retry A → B → thoát giữa B. Phải có đúng 3 ID, mỗi lượt lưu thành công một lần kể cả khi thử lại sau lỗi. B không nhận mẫu của A. Thoát sớm không được suy thành pass.
- Thử 200 → nhiều 503 hoặc timeout → 200. Phải đánh dấu mẫu cũ, không tự điền accuracy 100%, hit 300 hay sai số 0 ms. Chuyển động, nhả phím và đọc lặp một gói không sinh thêm kết quả đo.
- Giữ nguồn `observed`, `estimated`, `simulated` tách biệt. Không dùng dữ liệu ước tính hay mô phỏng để cập nhật hồ sơ thật. Kiểm tra mode khác Standard không bị chuyển nhầm thành Standard.
- Mốc tính tay: 300, 100, 50, miss cho accuracy Standard 37,5%. Với −10, 0, +10 ms, trung bình 0 và UR = 100 theo độ lệch chuẩn mẫu. Dịch đều cả ba sai số không đổi UR. Miss không sinh mẫu timing.
- Với chế độ chỉ quan sát, kiểm tra từ khởi tạo đến lúc thoát qua mọi điểm vào được hỗ trợ. Không khởi tạo backend điều khiển, lấy focus, xếp hay gửi input. Chỉ đóng tiến trình do ứng dụng tự mở.

### 2. Gợi ý đoạn luyện có bằng chứng (P2, phụ thuộc P1a)

Bản sửa hiện giới hạn ở phân tích offline. Dùng các tiêu chí sau để kiểm thử hồi quy và nghiệm thu phần tích hợp tiếp theo.

1. Giữ điều kiện coaching: `source` và `provenance` cùng là `observed`, `verified=true`, kết quả `pass` hoặc `fail`, ít nhất 20 mẫu timing hữu hạn. Hai lượt so sánh phải khác ID và trùng hash map, mode, mods, tốc độ. Một lượt không chứng minh xu hướng.
2. `practice_sections` cần **hai replay JSONL schema 2** thỏa các điều kiện trên, mode Standard, hash 32 ký tự hex, không có mod hỗ trợ chơi đã nhận diện. Timeline phải khớp dãy sai số; ghép theo mã nốt và thời điểm trên bản đồ. Nếu có bảng đếm kết quả, không loại nào được thấp hơn số quan sát trên timeline. Cho phép tổng cao hơn, nhưng không tự gán vị trí cho phần dư. Chia trục thời gian thành các khoảng 10 giây không chồng lấn. Mỗi khoảng cần ít nhất 5 hit khớp trải trên ít nhất 2 thời điểm và ít nhất 3 sai số có trị tuyệt đối ≥ 40 ms ở mỗi lượt. Chọn tối đa 3 đoạn, lấy thời điểm của hit khớp đầu và cuối trong khoảng, không mặc định mỗi đoạn dài 10 giây. Đây là ngưỡng gợi ý luyện tập, không phải quy tắc chấm điểm của game.
3. Một lượt, bản tóm tắt không có timeline, thiếu thời điểm hay không có đủ nốt khớp phải trả `practice_sections: []`. Có thể vẫn hiển thị thống kê chung nếu dữ liệu hợp lệ. Kiểm tra ranh giới 5 hit, 3 lần lệch, ±40 ms và nốt nằm đúng ranh 10 giây. So sánh `shiori-osu coach current.json --previous previous.json` với hàm Python; không sửa dữ liệu gốc.
4. **Chặn tích hợp dashboard:** `Observer` hiện không có thời điểm cho từng mẫu timing; `evaluation/game_memory.py` lưu sai số nhưng không lưu timeline cho API lịch sử. Không suy thời điểm từ thứ tự mẫu. Chỉ mở gợi ý theo đoạn trên dashboard sau khi có nguồn thời điểm đáng tin, lưu tối thiểu dữ liệu cần thiết và kiểm thử từ thu thập đến hiển thị. Giữ tương thích với lịch sử cũ.
5. **Sau khi ghép nốt được kiểm chứng:** gắn nhãn jump, stream, burst và slider từ beatmap tham chiếu. Mỗi bài tập phải dẫn về nốt và số liệu cụ thể; cho người chơi chọn thời lượng, rồi đo lại trên cùng điều kiện. Không tự điều chỉnh cấu hình âm thanh của game.
6. Chưa coi đây là hỗ trợ `.osr` hay chẩn đoán nguyên nhân miss. Trước P1b, giữ ca slider L dài 300 qua (0,0), (100,0), (100,100), (200,100) và đối tượng dài 12 giây còn truy vấn được ở giây 11. Thử đúng mốc kết thúc và ngay sau đó.

### 3. Mở rộng mô phỏng song song P2 (P3, phụ thuộc P1a)

Cùng seed và cấu hình phải cho cùng sự kiện và báo cáo, trừ thời gian đo benchmark. Ghi seed, cấu hình và phiên bản bộ sinh để tái hiện. Trình xem nội bộ dùng đồng hồ ảo và backend giả; không mở Win32 hay gửi input tới game. Tách thư mục tạm, kiểm tra lịch sử trước/sau không đổi. CLI phải từ chối ghi đè, trả mã 2 cho đầu vào sai và không tư vấn từ phiên mô phỏng. Không dùng benchmark mô phỏng thay cho đo độ trễ thực.

### 4. Nghiệm thu theo từng lớp (P4, sau P2 và P3)

- Dashboard: phân biệt mất kết nối, dữ liệu cũ, không có mẫu và 0 ms thật. Ẩn coaching khi đang chơi. Kiểm thử chọn nơi lưu, xuất và xóa một phiên mà không ảnh hưởng phiên khác, không tự tải replay lên mạng. Ghi cấu hình máy, thời lượng, số mẫu, CPU/RAM, thời gian mỗi khung hình và p95 khi có phép đo thực.
- Đóng gói: kiểm tra wheel trong môi trường sạch ngoài repo. `tests/wheel_smoke.py` chỉ xác nhận CLI offline và template, không xác nhận dashboard chạy thực hoặc đủ dependency cho Win32.
- CI: lưu log theo đúng bản mã của cả hai phiên bản Python. Soak dùng backend giả, không phải một lượt chơi thật. Nếu có lỗi, giữ bản ghi và fixture để tái hiện; hoàn tác riêng thay đổi gây lỗi, không reset cây làm việc.

## Rà soát bổ sung · Đọc beatmap, tốc độ, click và Aim

Đợt này tách sửa dữ liệu beatmap khỏi phân tích tốc độ, click và sai số Aim. Không coi thay đổi offline là thay đổi cách game nhận input. Các kết quả dưới đây đến từ dữ liệu tổng hợp hoặc backend giả, không phải game/Tosu thật.

| Phần | Thay đổi đã kiểm tra | Phần còn cần xác nhận |
| --- | --- | --- |
| Đọc beatmap | `beatmap/parser.py` lọc giá trị số không hợp lệ và thời lượng bị tràn; giữ thứ tự nốt hợp lệ và quy ước timing NaN cũ để không sinh slider tick. 31 test tập trung đạt; Ruff đạt phạm vi thay đổi. Kiểm tra chéo: 91 test đạt; fixture 2.000 slider và 250 điểm timing cho cùng mã băm thời lượng. | Đối chiếu với beatmap Standard tham chiếu. Chưa đổi cache/cách quét timing point; cần benchmark riêng trước khi nói đọc nhanh hơn. |
| Tốc độ và click | `offline_simulation.py` và `cli.py` nhận khoảng cách thời gian giữa nốt và độ dài bước nhảy giả lập, tính tốc độ cần thiết, khoảng giữa các click có mẫu, độ dao động và tần suất click. 40 test tập trung đạt, gồm 20 ca mới trong [test mô phỏng chuyển động](../tests/osu/unit/test_offline_motion.py); Ruff đạt phạm vi thay đổi. Ví dụ bên dưới cho 800 đơn vị osu!/giây theo cấu hình và 8 click/giây, cách nhau 125 ms. | Tốc độ di chuyển là yêu cầu danh nghĩa trên mẫu tạo, không phải tốc độ cursor đo được. Khoảng click mô phỏng không xác nhận độ trễ click thật. |
| AI Aim / RX Aim | `evaluation/aim_preview.py` so sánh hai nhãn mẫu AI/RX trên cùng mục tiêu bằng sai số vị trí median và p95. Chỉ cặp đủ dữ liệu đi vào cả hai thống kê; cặp thiếu được đếm riêng. Không gọi mô hình hay lấy dữ liệu từ game. 22 test đạt; Ruff đạt phạm vi thay đổi. Demo có 3 cặp đủ, 1 cặp thiếu; mỗi nhãn gần hơn một lần và hòa một lần. | Sai số tọa độ cuối trên mẫu ghép không nói lên tốc độ đường đi, độ trễ click hay hiệu quả AI Aim/RX Aim với game thật. |

Có thể chạy hai ví dụ offline từ gốc repo, không cần mở game:

```powershell
python -B -m src.gameplay.osu.cli simulate --notes 4 --interval-ms 125 --jump-distance-osu 100 --early-ms 0 --late-ms 0 --miss-rate 0 --missing-rate 0
python -B -m src.gameplay.osu.evaluation.aim_preview --demo
```

**Kiểm tra chéo toàn đợt trên Windows:** 239 test tập trung thuộc 15 mô-đun đạt trong 2,21 giây; Ruff đạt trên 7 tệp thay đổi. Mã SHA của source/test, 99 mục đã stage và 17 tệp dữ liệu runtime không đổi trước và sau kiểm thử. Không cộng các số với đợt P2. Chưa chạy đủ ma trận CI hay game/Tosu thật. Không dùng test giả lập làm căn cứ khẳng định độ trễ, tỉ lệ hit, tương thích online hay an toàn tài khoản.

## Observe · Đọc snapshot cục bộ

Đã thêm `python -B -m src.gameplay.osu.observation --read-only`, đọc một tệp chỉ định bằng `--snapshot` rồi thoát. Không có nguồn thì báo `unavailable`; không tự kết nối Tosu, mở/đóng tiến trình hay ghi dữ liệu. [Cách dùng và định dạng JSON](DEVELOPMENT.md#kiểm-tra-snapshot-observe).

**Kiểm thử Windows:** **284 test tập trung đạt trong 1,81 giây** và Ruff đạt trên các tệp mã đã sửa. Kiểm tra riêng với thao tác ghi, mạng và tạo tiến trình bị chặn cũng đạt. 99 mục đã stage và dấu vân tay của 19 tệp dữ liệu hiện có không đổi. Mã SHA rút gọn: `48c624a0` (Observe), `43f818e5` (snapshot), `22a32164` (test). Nguồn xuất snapshot trực tiếp chưa được triển khai ở đây. `fresh` chỉ nói về thời điểm ghi nhận mà tệp khai báo, không xác nhận osu! đang chơi hoặc đã thử Solo thật.

## Chạy lại từ gốc repo

Dùng môi trường phát triển đã kích hoạt theo [DEVELOPMENT.md](DEVELOPMENT.md). Chạy riêng từng bước; dừng khi có lỗi. Ghi ngày, phiên bản Python, mã nguồn đã dùng, lệnh và kết quả. Bài soak mặc định trong suite không thay thế lượt 120 giây.

```powershell
python -m ruff check --no-cache .
python -B -m pytest -q -p no:cacheprovider tests/osu/test_coaching.py tests/osu/test_coaching_api.py tests/osu/test_offline_simulation.py tests/osu/test_replay_report.py tests/osu/test_observation.py tests/osu/unit/test_offline_cli.py tests/osu/unit/test_practice_sections.py
python -B -m pytest -q -p no:cacheprovider
python -B tests/wheel_smoke.py
$oldSoak = $env:OSU_SOAK_SECONDS
try {
    $env:OSU_SOAK_SECONDS = "120"
    python -B -m pytest tests/osu/soak -q -s -p no:cacheprovider
} finally {
    $env:OSU_SOAK_SECONDS = $oldSoak
}
```
