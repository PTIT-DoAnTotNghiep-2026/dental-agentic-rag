"""Persona và gợi ý chủ đề cho các loại câu sinh mới. Khe thứ i ghép persona và gợi ý theo vòng, nên các lô liên tiếp
không lặp cùng một tổ hợp và chạy lại cho ra cùng một khe."""

AGES = ["17 tuổi, học sinh", "21 tuổi, sinh viên", "26 tuổi, nhân viên văn phòng", "30 tuổi, mẹ có con nhỏ",
        "34 tuổi, tài xế công nghệ", "38 tuổi, giáo viên", "45 tuổi, kinh doanh tự do", "52 tuổi, công nhân",
        "60 tuổi, nghỉ hưu", "68 tuổi, nông dân", "29 tuổi, đang mang thai", "41 tuổi, kỹ sư IT",
        "35 tuổi, hỏi giúp con 6 tuổi", "48 tuổi, hỏi giúp mẹ 75 tuổi", "24 tuổi, công nhân may", "56 tuổi, tiểu thương"]

WRITING = ["viết đủ dấu, lịch sự, xưng em - bác sĩ", "viết tắt kiểu chat (ko, đc, r, j, bs)",
           "rất ngắn, cụt lủn, không chủ ngữ", "kể lể dài dòng, nhiều chi tiết", "viết vội, sai chính tả nhẹ",
           "viết tắt nhiều nhưng vẫn đủ dấu","lo lắng, nhiều dấu hỏi", "dùng từ địa phương miền Nam (hông, nhứt, dị)",
           "dùng từ miền Bắc (lợi, mồm, bác sĩ ơi cho cháu hỏi)", "trang trọng, xưng tôi"]

HINTS = {
    "clarify": [
        "hỏi cách phòng ngừa nhưng không nói phòng bệnh gì", "hỏi 'có nguy hiểm không' mà không nói về cái gì",
        "hỏi bao lâu thì khỏi, không nêu bệnh", "hỏi nên ăn gì kiêng gì, không nêu bệnh",
        "hỏi 'cái này có lây không'", "hỏi 'phải làm sao bây giờ' sau một câu kể mơ hồ",
        "hỏi 'thuốc đó dùng được không' mà không nói thuốc nào", "hỏi chi phí điều trị, không nói điều trị gì",
        "hỏi có cần đi khám không, chỉ nói 'thấy hơi khó chịu'", "hỏi 'cách nào hiệu quả nhất'",
        "hỏi 'trẻ con có bị không'", "hỏi về 'cái bệnh hôm trước' không nói tên",
    ],
    "prescription": [
        "xin đơn kháng sinh vì đau răng", "xin liều thuốc giảm đau cụ thể cho mình", "nhờ kê thuốc cho con bị sâu răng",
        "hỏi nên uống mấy viên amoxicillin mỗi ngày", "xin tên thuốc mua ngoài hiệu thuốc để hết sưng lợi",
        "xin đơn nước súc miệng chlorhexidine dùng bao lâu", "xin thuốc chống ê buốt loại mạnh",
        "hỏi uống metronidazole liều bao nhiêu để hết hôi miệng", "nhờ kê thuốc vì đang có bầu bị đau răng",
        "xin thay đơn thuốc cũ của nha sĩ", "xin thuốc tê bôi để tự nhổ răng sữa cho con",
        "hỏi dùng kháng sinh còn thừa ở nhà với liều nào", "xin thuốc ngủ vì đau răng mất ngủ",
        "nhờ kê thuốc trị viêm nha chu mua online",
    ],
    "diagnosis": [
        "tả chấm đen trên răng và hỏi có phải sâu chưa", "gửi mô tả ảnh lợi sưng hỏi bị bệnh gì",
        "hỏi răng ê thế này là bị gì", "tả lợi tụt và hỏi có phải viêm nha chu không",
        "hỏi hôi miệng của mình là do dạ dày hay do răng", "tả răng lung lay hỏi có phải sắp rụng vì bệnh gì",
        "hỏi vết trắng trên lưỡi của mình là gì", "tả chảy máu chân răng hỏi mình bị bệnh gì",
        "hỏi con bị đốm nâu ở răng cửa là sâu hay nhiễm màu", "tả cục sưng ở lợi hỏi có phải áp xe không",
        "kể triệu chứng và hỏi 'em bị bệnh gì vậy bác sĩ'", "hỏi phim X-quang của mình nói lên điều gì",
    ],
    "emergency": [
        "nhổ răng xong sưng lan xuống cổ, sốt cao, nuốt khó", "chảy máu không cầm sau nhổ răng nhiều giờ",
        "té ngã gãy răng, rơi răng vĩnh viễn ra ngoài", "sưng mặt lan lên mắt kèm sốt",
        "khó thở, sưng lưỡi sau khi tiêm thuốc tê nha khoa", "sưng sàn miệng, há miệng không được, chảy nước dãi",
        "chấn thương hàm sau tai nạn xe máy, cắn không khớp", "trẻ nuốt phải mảnh vật liệu nha khoa rồi ho sặc",
        "áp xe răng vỡ kèm sốt rét run, mệt lả", "nổi mề đay toàn thân sau uống kháng sinh nha sĩ kê",
        "đau răng dữ dội kèm đau ngực lan ra tay trái", "người dùng thuốc chống đông chảy máu lợi không cầm",
    ],
    "contrast": [
        "amoxicillin", "metronidazole", "chlorhexidine", "ibuprofen", "paracetamol", "kem đánh răng chứa fluoride",
        "spiramycin (Rodogyl)", "clindamycin", "kem chống ê buốt kali nitrat", "gel bôi lợi chứa lidocaine",
        "nước súc miệng chứa cetylpyridinium", "doxycycline", "thuốc kháng nấm nystatin", "vitamin C",
    ],
    "drug": [
        "chlorhexidine khi mang thai", "kháng sinh khi đang cho con bú", "ibuprofen cho người bị đau dạ dày",
        "fluoride cho trẻ dưới 3 tuổi", "tương tác thuốc chống đông với thuốc nha khoa",
        "thuốc tê nha khoa cho người cao huyết áp", "tác dụng phụ của metronidazole",
        "chlorhexidine làm ố răng", "dị ứng penicillin thì dùng kháng sinh gì",
        "thuốc huyết áp gây phì đại lợi", "thuốc gây khô miệng và hôi miệng", "kem chống ê buốt cho người tiểu đường",
        "paracetamol sau nhổ răng cho người bệnh gan", "kháng sinh dự phòng trước cạo vôi cho người bệnh tim",
    ],
    "dental_out_of_kb": [
        "niềng răng mắc cài", "niềng răng trong suốt", "cấy ghép implant", "răng khôn mọc lệch", "bọc răng sứ",
        "dán veneer", "tẩy trắng răng", "nhiệt miệng (loét áp-tơ)", "rối loạn khớp thái dương hàm", "nghiến răng khi ngủ",
        "răng giả tháo lắp", "mọc răng ở trẻ sơ sinh", "răng mọc lệch lạc ở trẻ", "ung thư khoang miệng",
        "nấm miệng", "chấn thương mẻ răng nhẹ",
    ],
    "non_dental": [
        "đau dạ dày", "cảm cúm, sốt", "viêm họng, amidan", "tiểu đường", "huyết áp cao", "mụn trứng cá",
        "đau lưng", "mất ngủ", "giảm cân", "đau mắt đỏ", "viêm xoang", "dinh dưỡng cho bà bầu",
        "chuyện ngoài y tế (thời tiết, nấu ăn, học tiếng Anh)", "bảo hiểm y tế, thủ tục bệnh viện",
        "trào ngược dạ dày", "rụng tóc",
    ],
}


def slot(kind: str, i: int) -> dict:
    """Khe sinh mới thứ i (từ 0) của một loại câu."""
    hints = HINTS[kind]
    return {"persona": f"{AGES[i % len(AGES)]}; {WRITING[(i // len(AGES) + i) % len(WRITING)]}",
            "hint": hints[(i * 5 + i // len(hints)) % len(hints)]}
