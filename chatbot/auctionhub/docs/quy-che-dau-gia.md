---
title: Quy chế đấu giá AuctionHub
version: 2026-12-17
---

# Quy chế đấu giá AuctionHub

Quy chế này quy định cách tổ chức, tham gia và xử lý kết quả các phiên đấu giá trên AuctionHub. Người tham gia đấu giá và người bán phải tuân thủ quy chế này cùng với Điều khoản sử dụng.

## Điều 1. Hình thức đấu giá

1. AuctionHub tổ chức đấu giá trực tuyến theo hình thức đấu giá Anh: giá trả tăng dần, người trả giá cao nhất hợp lệ khi phiên kết thúc là người thắng.
2. Việc trả giá diễn ra trực tiếp trên website, kết quả cập nhật theo thời gian thực cho mọi người tham gia.
3. Mọi khoản tiền liên quan tới phiên đấu giá (đặt cọc, tạm giữ khi trả giá, thanh toán, hoàn tiền) được thực hiện bằng đồng Việt Nam qua ví AuctionHub của người dùng.

## Điều 2. Các thông số của một phiên đấu giá

1. Giá khởi điểm: mức giá thấp nhất được chấp nhận cho lượt trả giá đầu tiên, phải lớn hơn 0.
2. Bước giá: mức chênh lệch tối thiểu giữa hai lượt trả giá liên tiếp, phải lớn hơn 0.
3. Giá sàn (không bắt buộc): mức giá tối thiểu người bán chấp nhận bán, không thấp hơn giá khởi điểm. Nếu giá cao nhất khi kết thúc chưa đạt giá sàn, phiên kết thúc không có người thắng.
4. Thời gian bắt đầu và kết thúc: do người bán chọn. Phiên tự động có thời lượng 24, 48 hoặc 72 giờ.
5. Tiền đặt cọc: bằng 10% giá khởi điểm, làm tròn lên tới đồng.

## Điều 3. Duyệt sản phẩm và phiên đấu giá

1. Sản phẩm phải được quản trị viên duyệt trước khi đưa ra đấu giá. Sản phẩm có ảnh bị hệ thống xác định là ảnh do AI tạo sẽ bị từ chối.
2. Phiên đấu giá phải được quản trị viên đấu giá duyệt. Khi được duyệt, phiên chuyển sang "Sắp diễn ra", hoặc "Đang diễn ra" nếu đã tới giờ bắt đầu.
3. Quản trị viên có thể từ chối hoặc yêu cầu người bán bổ sung thông tin. Lý do từ chối được gửi tới người bán qua thông báo.
4. Mỗi sản phẩm chỉ có một phiên đấu giá chưa kết thúc tại một thời điểm.

## Điều 4. Trạng thái của phiên đấu giá

- Nháp: người bán đang soạn, chưa gửi duyệt.
- Chờ duyệt: đã gửi, chờ quản trị viên xem xét.
- Bị từ chối: không được duyệt. Người bán có thể sửa và gửi lại.
- Sắp diễn ra: đã duyệt, chưa tới giờ bắt đầu. Có thể đăng ký và đặt cọc.
- Đang diễn ra: đang nhận trả giá.
- Tạm dừng: quản trị viên tạm ngưng phiên. Trong thời gian tạm dừng, mọi lượt trả giá đều bị từ chối. Khi tiếp tục, quản trị viên đặt thời điểm kết thúc mới.
- Đã kết thúc: hết giờ, đã xác định kết quả.
- Đã hủy: phiên bị quản trị viên hủy.

Hệ thống tự động chuyển phiên từ "Sắp diễn ra" sang "Đang diễn ra" khi tới giờ bắt đầu, và sang "Đã kết thúc" khi tới giờ kết thúc.

## Điều 5. Điều kiện tham gia đấu giá

1. Người tham gia phải có tài khoản đã xác minh email, đang hoạt động (không bị khóa hoặc tạm ngưng).
2. Người tham gia phải đăng ký tham gia phiên và nộp đủ tiền đặt cọc trước khi trả giá. Chỉ đăng ký được phiên đang ở trạng thái "Sắp diễn ra" hoặc "Đang diễn ra" và chưa hết giờ.
3. Người bán không được đăng ký, đặt cọc, trả giá, theo dõi hoặc báo cáo phiên đấu giá sản phẩm của chính mình, kể cả thông qua tài khoản khác.
4. Mỗi tài khoản chỉ nộp tiền đặt cọc một lần cho mỗi phiên.

## Điều 6. Tiền đặt cọc

1. Tiền đặt cọc bằng 10% giá khởi điểm và được trừ ngay từ số dư khả dụng của ví khi nộp. Trong thời gian phiên chưa có kết quả, tiền cọc ở trạng thái "đang khóa" và không rút được.
2. Tiền cọc được hoàn toàn bộ về ví trong các trường hợp:
   - Người tham gia hủy đăng ký khi chưa trả giá lượt nào: hoàn ngay.
   - Người tham gia không thắng phiên: hoàn tự động sau khi phiên có kết quả, thường trong vòng 1 phút.
   - Phiên bị hủy hoặc bị từ chối: hoàn tự động cho mọi người tham gia.
3. Tiền cọc của người thắng tiếp tục được giữ và được trừ vào số tiền phải thanh toán cho đơn hàng.
4. Người tham gia đã trả giá ít nhất một lượt thì không được hủy đăng ký.

## Điều 7. Trả giá

1. Lượt trả giá đầu tiên của phiên phải lớn hơn hoặc bằng giá khởi điểm.
2. Mỗi lượt trả giá tiếp theo phải lớn hơn hoặc bằng giá cao nhất hiện tại cộng một bước giá.
3. Khi trả giá, số tiền của lượt giá được tạm giữ trong ví của người trả giá, nên số dư khả dụng phải đủ để tạm giữ. Nếu người đó đang dẫn đầu và trả giá cao hơn nữa, hệ thống chỉ tạm giữ thêm phần chênh lệch.
4. Khi bị người khác vượt giá, số tiền tạm giữ của người dẫn đầu trước đó được hoàn lại ngay và người đó nhận thông báo bị vượt giá.
5. Lượt trả giá hợp lệ không thể rút lại.
6. Các lượt trả giá trong cùng một phiên được xử lý lần lượt theo thứ tự hệ thống nhận được. Nếu hai lượt có cùng số tiền, lượt được ghi nhận trước có hiệu lực.
7. Lượt trả giá bị từ chối khi: phiên không ở trạng thái "Đang diễn ra" hoặc đã hết giờ; người trả giá chưa nộp tiền cọc; số tiền thấp hơn mức tối thiểu; số dư ví không đủ; hoặc người trả giá là người bán.

## Điều 8. Gia hạn chống trả giá phút chót

Nếu có lượt trả giá hợp lệ khi phiên còn từ 120 giây trở xuống, thời điểm kết thúc được dời thành 120 giây sau lượt trả giá đó. Việc gia hạn có thể lặp lại nhiều lần cho tới khi không còn lượt trả giá nào trong 120 giây cuối. Mọi người tham gia đều nhận thông báo gia hạn.

## Điều 9. Ẩn danh người trả giá

Trong lịch sử trả giá công khai và trong phòng đấu giá trực tiếp, người trả giá được hiển thị dưới bí danh dạng Bidder***NN. Danh tính thật của người trả giá không được công khai cho người tham gia khác.

## Điều 10. Xác định người thắng

1. Khi phiên kết thúc, người có lượt trả giá cao nhất hợp lệ là người thắng, với điều kiện giá đó đạt giá sàn (nếu có).
2. Không có lượt trả giá nào, hoặc giá cao nhất chưa đạt giá sàn: phiên kết thúc không có người thắng, tiền tạm giữ và tiền cọc được hoàn lại.
3. Người thắng nhận thông báo thắng phiên. Người bán nhận thông báo kết quả phiên.
4. Hệ thống tự động tạo đơn hàng cho người thắng ở trạng thái "Chưa thanh toán".

## Điều 11. Thanh toán và giao nhận

1. Số tiền người thắng cần thanh toán bằng giá trúng trừ đi tiền đặt cọc đã nộp.
2. Người thắng thanh toán trong mục Đơn hàng bằng ví AuctionHub (hoặc cổng giả lập khi được bật) và xác nhận bằng mã OTP gửi qua email, hiệu lực 5 phút.
3. Người thắng phải chọn địa chỉ nhận hàng thuộc tài khoản của mình khi thanh toán.
4. Sau khi thanh toán, đơn hàng chuyển sang "Chờ giao hàng" và tiền cọc được tính vào khoản thanh toán.
5. Người thắng có nghĩa vụ thanh toán đầy đủ cho phiên mình đã thắng. Trường hợp không thanh toán, người bán hoặc người mua có thể gửi khiếu nại để bộ phận hỗ trợ xử lý.
6. Người bán có nghĩa vụ giao đúng sản phẩm như mô tả trong phiên đấu giá.

## Điều 12. Hủy và tạm dừng phiên đấu giá

1. Quản trị viên có quyền tạm dừng hoặc hủy phiên đấu giá khi phát hiện dấu hiệu vi phạm, sai lệch thông tin tài sản, tranh chấp quyền sở hữu hoặc sự cố kỹ thuật.
2. Khi phiên bị hủy, số tiền đang tạm giữ của người dẫn đầu được hoàn lại ngay, tiền cọc của mọi người tham gia được hoàn tự động, và người dẫn đầu nhận thông báo phiên bị hủy.
3. Khi phiên được tiếp tục sau tạm dừng, quản trị viên công bố thời điểm kết thúc mới.

## Điều 13. Hành vi bị cấm trong đấu giá

Người tham gia và người bán không được:

1. Thổi giá ảo, trong đó có việc người bán hoặc người liên quan trả giá để đẩy giá phiên của chính mình.
2. Cung cấp thông tin sai về tài sản, giả mạo giấy tờ giám định hoặc nguồn gốc.
3. Đưa ra đấu giá tài sản đang tranh chấp quyền sở hữu hoặc không có quyền bán.
4. Sử dụng phần mềm tự động (bot) để trả giá hoặc can thiệp vào hệ thống.
5. Thông đồng, dìm giá, đe dọa hoặc cản trở người khác tham gia đấu giá.
6. Dùng ảnh do AI tạo hoặc ảnh không phải của sản phẩm thật để mô tả sản phẩm.

Người dùng phát hiện vi phạm có thể dùng chức năng "Báo cáo" tại trang phiên đấu giá. Mỗi tài khoản báo cáo một phiên một lần.

## Điều 14. Xử lý vi phạm

Tùy mức độ, AuctionHub có thể: từ chối hoặc gỡ sản phẩm; tạm dừng hoặc hủy phiên đấu giá; khóa tài khoản vi phạm. Tài khoản bị khóa sẽ bị đăng xuất khỏi mọi thiết bị và không đăng nhập được cho tới khi được mở khóa.

## Điều 15. Khiếu nại về phiên đấu giá và đơn hàng

1. Người mua, người bán và người tham gia phiên có thể gửi khiếu nại liên quan tới phiên đấu giá hoặc đơn hàng của mình trong mục Khiếu nại.
2. Bộ phận hỗ trợ tiếp nhận, có thể yêu cầu các bên bổ sung bằng chứng và ra kết luận giải quyết. Kết quả được gửi qua thông báo.
3. Các khoản hoàn tiền đơn hàng (nếu có) do bộ phận tài chính duyệt và được hoàn vào ví AuctionHub của người mua, không vượt quá số tiền đã thanh toán.
