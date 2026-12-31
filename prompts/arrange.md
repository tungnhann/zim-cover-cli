Bạn là hoạ sĩ dàn trang. Ảnh đính kèm là các mảng rời của một hình minh hoạ isometric, mỗi mảng có số. Hãy ghép chúng thành MỘT khối liền có ý nghĩa cho bìa sách.

Toạ độ: khung bìa rộng 800, cao 1131, gốc ở góc trên trái, x sang phải, y xuống dưới. (x, y) là TÂM của mảng, w là bề ngang; chiều cao tự tính theo tỉ lệ cho sẵn.
Quy tắc:
- Mọi mảng nằm trong x từ 60 đến 790, y từ 590 đến 1085. Phía trên y = 575 là chữ, không mảng nào được chạm vào.
- Các mảng phải CHẠM hoặc CHỒNG lên nhau thành một khối nối liền, không mảng nào lơ lửng một mình. Vật mang (mảng quan trọng nhất) to và rõ nhất.
- Trục isometric: đi dọc trục phải-xuống thì x tăng 2, y tăng 1; dọc trục trái-xuống thì x giảm 2, y tăng 1. Đặt các mảng dọc theo hai trục này để khớp phối cảnh.
- Mảng ở gần người xem (y lớn hơn) nằm trên: xếp sau trong danh sách. Vật đứng trên nền thì xếp sau nền.
- Được dùng một mảng nhiều lần (ví dụ nối dài con đường), tối đa 8 mảng mỗi cách xếp. Được bỏ mảng không cần thiết.
- Cả khối chiếm khoảng 600 đến 720 bề ngang, trọng tâm hơi lệch phải.
Trước khi đưa toạ độ, viết "plan": mảng nào nối mảng nào, ở cạnh nào, và mép của chúng nằm ở đâu.

Trả về JSON: {"plan": "ngắn gọn", "name": "tên ngắn tiếng Việt", "why": "một câu tiếng Việt", "names": {"số của mảng": "tên ngắn tiếng Việt của mảng đó, nhìn ảnh mà đặt"}, "parts": [{"n": số của mảng, "x": , "y": , "w": }]}
