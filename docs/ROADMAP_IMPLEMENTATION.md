# Roadmap triển khai Shiori Osu Player

- **An toàn cửa sổ:** bỏ tự khôi phục game đã thu nhỏ; kiểm tra đúng cửa sổ foreground, bỏ hàng đợi cũ khi mất/quay lại tiêu điểm. Xác minh bằng mock; còn kiểm thử thủ công cần môi trường phù hợp.
- **Beatmap và chất lượng dữ liệu:** bỏ dòng số liệu không hợp lệ, giữ timing point có nghĩa, kiểm tra hình học và overlap khi truy vấn.
- **Phân tích offline:** nhịp bấm, tốc độ di chuyển theo mục tiêu mẫu, so sánh AI/RX trên fixture và kiểm tra JSONL. Quan sát chỉ đọc snapshot đã cung cấp; chưa có nguồn theo dõi game trực tiếp được xác minh.
- **Coaching:** chỉ đưa gợi ý theo đoạn khi hai lượt đo tương thích có thời điểm và ID nốt đối chiếu được. Không tự tạo thời điểm cho lượt thiếu dữ liệu.
- **Tiếp theo:** mở rộng fixture hợp lệ, xác minh bản cài độc lập và quy trình CI riêng cho offline, cải thiện chỉ số theo kết quả thực đo. Không dùng benchmark mô phỏng để suy luận hiệu năng gameplay thật.

Xem [hướng dẫn phát triển](DEVELOPMENT.md). Không đưa dữ liệu chơi, config riêng hoặc log cục bộ vào commit.
