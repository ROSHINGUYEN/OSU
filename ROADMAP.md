# Roadmap nâng cấp Shiori osu!

Cập nhật: **14/11/2026**. Trạng thái: **đề xuất triển khai**, chưa phải tính năng đã phát hành.

Mục tiêu là giúp người chơi cải thiện timing, aim, đọc pattern và sức bền qua dữ liệu phiên chơi, phản hồi sau bài và luyện tập có mục tiêu. Ưu tiên osu!standard trước; các mode khác cần công thức và bộ dữ liệu kiểm chứng riêng.

## 1. Nền tảng hiện có

| Thành phần | Cơ sở trong repo | Việc cần bổ sung |
| --- | --- | --- |
| Thống kê accuracy, combo, timing, UR | `src/gameplay/osu/evaluation/metrics.py` | Tách thống kê cả phiên và cửa sổ gần nhất; kiểm chứng theo mode |
| Nguồn dữ liệu quan sát/ước lượng/mô phỏng | `src/gameplay/osu/evaluation/feedback.py` | Giữ nguồn gốc ở từng mẫu và trong báo cáo xuất ra |
| Ghi và đọc sự kiện JSONL | `src/gameplay/osu/evaluation/telemetry.py` | Phiên bản schema, kiểm tra dữ liệu, phân tích lại độc lập |
| Parser và timeline beatmap | `src/gameplay/osu/beatmap/` | Ghép kết quả với timestamp, object và pattern |
| Backend mock và bộ kiểm thử | `src/gameplay/osu/input/backends/mock_backend.py`, `tests/osu/` | Runner phân tích offline không khởi tạo đầu vào Win32 |

Đọc lại JSONL hiện có chưa tương đương hỗ trợ import replay `.osr`. Chế độ chỉ quan sát cũng cần được triển khai và kiểm chứng riêng: tắt auto-aim ở launcher hiện tại vẫn có thể để lại hành vi tự bấm phím.

## 2. Phạm vi và giới hạn

- Công cụ coaching chỉ quan sát và đưa phản hồi; người chơi tự điều khiển.
- Mô phỏng dùng dữ liệu tổng hợp có nhãn trong môi trường offline, phục vụ minh họa và kiểm thử.
- Không đưa né anti-cheat, che giấu bot, giả mạo replay người thật hoặc điều tiết thành tích để tránh phát hiện vào kế hoạch này.
- Không cam kết “anti-ban”. Các tuyên bố bảo vệ tài khoản trong tài liệu hiện tại chưa phải bằng chứng về độ an toàn hoặc sự cho phép của nền tảng.

## 3. Các mốc triển khai

### P0 — Chế độ chỉ quan sát và dữ liệu đáng tin cậy

**Ưu tiên đầu tiên; là điều kiện để bắt đầu đo tiến bộ của người chơi.**

- [ ] Thêm chế độ `observe` rõ ràng: không tạo backend gửi input, không xếp lịch bấm phím và không bật auto-aim/humanizer.
- [ ] Hiển thị chế độ đang chạy trong console và ghi vào metadata phiên.
- [ ] Lưu ID phiên duy nhất, game version, mode, beatmap hash, mods, tốc độ chơi, nguồn dữ liệu và phiên bản schema.
- [ ] Lưu timing gốc, đơn vị và quy ước dấu: âm là sớm, dương là trễ; ghi rõ cách xử lý tốc độ chơi khi so sánh.
- [ ] Tách mẫu quan sát, ước lượng và mô phỏng; dữ liệu thiếu hiển thị “chưa đủ dữ liệu”.
- [ ] Giữ toàn bộ mẫu hợp lệ cho thống kê cả phiên; thống kê 500 mẫu gần nhất phải mang nhãn riêng.
- [ ] Kiểm chứng accuracy theo mode; UR phải ghi số mẫu và quy ước độ lệch chuẩn, không suy ra timing từ miss.
- [ ] Rà soát các tuyên bố “0ms”, “100%”, “anti-ban” trong README theo bằng chứng đo thực tế.

**Nghiệm thu:** chạy một phiên observe và các tình huống pause/restart/mất kết nối không phát sinh lệnh chuột/phím từ ứng dụng. Bộ dữ liệu tham chiếu có kết quả tính tay phải khớp báo cáo; không trộn dữ liệu tổng hợp vào thống kê người chơi.

### P1 — Báo cáo sau bài và phân tích replay

Phụ thuộc: P0.

- [ ] Báo cáo accuracy, miss, combo, UR, timing trung bình và phân bố sớm/trễ theo đoạn bài.
- [ ] Đánh dấu timestamp cần xem lại, kèm bằng chứng và độ tin cậy. Khi chưa đủ dữ liệu, không kết luận lỗi aim hay lỗi timing.
- [ ] Import JSONL với kiểm tra schema, timestamp, bản ghi trùng và dữ liệu lỗi.
- [ ] Bổ sung import `.osr` thành hạng mục riêng: xác minh beatmap hash, mode, mods và thời gian replay trước khi ghép object.
- [ ] Hiển thị timeline để xem lại đoạn lỗi và xuất báo cáo cục bộ.
- [ ] Nếu có mẫu con trỏ, minh họa đường đi thực tế, khoảng cách tới object và phần slider bị mất bám.

**Nghiệm thu:** cùng dữ liệu đầu vào cho cùng báo cáo; chỉ rõ đoạn thiếu dữ liệu. Đối chiếu timestamp và phán định với replay tham chiếu trước khi công bố hỗ trợ một phiên bản game.

### P2 — Bài tập cá nhân hóa để chơi tốt hơn

Phụ thuộc: báo cáo P1 đã được kiểm chứng.

- [ ] Phân nhóm jump, stream, burst, slider và đổi nhịp từ beatmap; lưu BPM, độ dài đoạn và độ khó liên quan.
- [ ] Xác định tối đa ba điểm cần luyện từ nhiều lượt chơi có thể so sánh, kèm ví dụ cụ thể.
- [ ] Gợi ý bài/đoạn luyện phù hợp khả năng hiện tại và nêu lý do lựa chọn.
- [ ] Tạo lịch luyện ngắn gồm khởi động, một kỹ năng chính, kiểm tra lại và nghỉ; thời lượng do người chơi điều chỉnh.
- [ ] So sánh trước/sau trên cùng map, mode, mods và tốc độ; hiển thị số lượt và biến thiên kết quả.
- [ ] Đưa gợi ý hiệu chỉnh audio offset từ mẫu đủ tin cậy để người chơi xem xét, không tự thay cấu hình game.

**Nghiệm thu:** mỗi gợi ý truy được về đoạn bài và số liệu; một lượt chơi tốt riêng lẻ không được ghi thành kết luận đã tiến bộ. Không đặt mục tiêu tăng PP hoặc đảm bảo FC.

### P3 — Mô phỏng offline cho minh họa và kiểm thử

Phụ thuộc: schema và runner offline từ P0–P1.

- [ ] Tạo bộ dữ liệu tổng hợp có seed cố định cho các tình huống sớm/trễ, bỏ nốt, mất mẫu và gián đoạn phiên.
- [ ] Gắn nhãn `simulated` ở từng sự kiện và báo cáo; lưu seed, cấu hình và phiên bản bộ sinh.
- [ ] Phát lại dữ liệu trong trình xem nội bộ, dùng backend mock và đồng hồ ảo; không gửi input vào game.
- [ ] Dùng mẫu lỗi tổng hợp để giải thích tác động của timing và đường di chuột trong bài học.
- [ ] Tách dữ liệu mô phỏng khỏi lịch sử tiến bộ của người chơi và tệp replay dùng nộp điểm.

**Nghiệm thu:** cùng seed và cấu hình tạo cùng dữ liệu; kiểm thử khẳng định runner không khởi tạo backend Win32 và không ghi đè phiên thật.

### P4 — Giao diện coaching và độ ổn định

Phụ thuộc: P1–P2; trình xem mô phỏng tích hợp sau P3.

- [ ] Dashboard cục bộ: tiến bộ theo kỹ năng, lịch luyện, timeline lỗi và nguồn dữ liệu.
- [ ] Ưu tiên phản hồi sau bài; thông báo trong lúc chơi do người dùng chọn để hạn chế gây phân tâm.
- [ ] Đo độ trễ, chi phí CPU/RAM và tác động lên frame time trên cấu hình thử nghiệm được công bố.
- [ ] Kiểm thử mất Tosu, dữ liệu cũ, pause/retry và thay beatmap; không nối nhầm hai phiên.
- [ ] Cho phép chọn nơi lưu, xuất và xóa dữ liệu của từng phiên; không tự tải replay lên dịch vụ khác.

**Nghiệm thu:** báo cáo chỉ dùng phiên tương ứng; giao diện hiển thị mất kết nối/dữ liệu cũ; số đo hiệu năng ghi rõ máy, phiên bản và cách đo.

## 4. Thứ tự thực hiện và đánh giá

1. Hoàn thành P0 và xác nhận observe không phát input.
2. Phát hành báo cáo JSONL ở P1, sau đó mới mở rộng `.osr`.
3. Kiểm chứng gợi ý luyện tập P2 bằng các lượt chơi có điều kiện tương đương.
4. Bổ sung dữ liệu mô phỏng P3 và giao diện P4 khi đường phân tích đã ổn định.

Mỗi mốc cần ghi commit, bộ dữ liệu kiểm chứng, kết quả nghiệm thu và giới hạn đã biết trước khi đánh dấu hoàn thành. Chưa ấn định ngày phát hành khi chưa đo khối lượng công việc.

Các chỉ số cần theo dõi: tỷ lệ phiên đủ dữ liệu, tỷ lệ ghép đúng object trên bộ tham chiếu, sai khác thống kê so với kết quả tham chiếu, timing/UR/miss qua nhiều lượt luyện tương đương và tác động hiệu năng. Các chỉ số này đo chất lượng coaching, không chứng minh khả năng tránh phát hiện hay tránh khóa tài khoản.
