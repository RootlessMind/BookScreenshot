
from bookscreenshot import sizing
from bookscreenshot.sizing import KB, MB


def test_both_white_samples_are_reproduced_exactly():
    small, large = sizing.SMALL_PIXELS, sizing.LARGE_PIXELS
    for fmt, (low, high) in sizing.PICTURE_KB.items():
        assert sizing.page_bytes(fmt, 95, small) == low * KB
        assert sizing.page_bytes(fmt, 95, large) == high * KB
    for fmt, (low, high) in sizing.PDF_KB.items():
        assert sizing.pdf_page_bytes(fmt, 95, small) == low * KB
        assert sizing.pdf_page_bytes(fmt, 95, large) == high * KB
    assert sizing.page_bytes("jpg", 95) == 281 * KB  # other spellings of the format
    assert sizing.page_bytes("PNG", 80) == sizing.page_bytes("PNG", 100)  # PNG has no quality


def test_pdf_pages_follow_the_samples_and_webp_pages_are_the_biggest():
    assert sizing.pdf_page_bytes("WEBP", 80) == 531 * KB  # stored as pixels
    assert sizing.pdf_page_bytes("PNG", 80) == 399 * KB
    assert sizing.pdf_page_bytes("JPEG", 85) < sizing.pdf_page_bytes("JPEG", 100)
    for pixels in (sizing.SMALL_PIXELS, sizing.LARGE_PIXELS, 1920 * 1009, 3840 * 2160):
        sizes = {f: sizing.pdf_page_bytes(f, 95, pixels) for f in sizing.FORMATS}
        assert sizes["WEBP"] > sizes["PNG"] > sizes["JPEG"]


def test_lower_quality_means_smaller_files_and_in_between_values_are_interpolated():
    for fmt in ("JPEG", "WEBP"):
        sizes = [sizing.page_bytes(fmt, q) for q in (100, 98, 95, 90, 85, 80)]
        assert sizes == sorted(sizes, reverse=True) and len(set(sizes)) == len(sizes)
        assert sizing.page_bytes(fmt, 10) == sizing.page_bytes(fmt, 80)  # below the list
    assert sizing.page_bytes("JPEG", 95) < sizing.page_bytes("JPEG", 97) < sizing.page_bytes(
        "JPEG", 100
    )


def test_size_grows_with_the_pixels_but_more_slowly():
    for fmt in sizing.FORMATS:
        one = sizing.page_bytes(fmt, 95, 1_000_000)
        double = sizing.page_bytes(fmt, 95, 2_000_000)
        assert one < double < 2 * one
    assert sizing.page_bytes("PNG", 100, 1) > 0


def test_capture_estimate_totals():
    both = sizing.estimate_capture(100, "JPEG", 95, sizing.REFERENCE_PIXELS, True, True)
    assert both.images == 100 * 281 * KB and both.pdf == 100 * 237 * KB
    assert both.final == both.images + both.pdf == both.peak  # both are kept
    pdf_only = sizing.estimate_capture(100, "JPEG", 95, sizing.REFERENCE_PIXELS, True, False)
    assert pdf_only.final == pdf_only.pdf and pdf_only.peak == pdf_only.images + pdf_only.pdf
    images_only = sizing.estimate_capture(100, "PNG", 95, sizing.REFERENCE_PIXELS, False, False)
    assert images_only.pdf == 0 and images_only.final == images_only.images == 100 * 489 * KB
    assert sizing.estimate_capture(0, "PNG", 100, 1000, True, True).peak == 0
    wide = sizing.estimate_capture(10, "PNG", 95, sizing.SMALL_PIXELS, True, True)
    assert wide.images == 10 * 175 * KB and wide.pdf == 10 * 144 * KB


def fake_free(monkeypatch, free_by_folder, same=True):
    monkeypatch.setattr(sizing, "free_bytes", lambda folder: free_by_folder[str(folder)])
    monkeypatch.setattr(sizing, "same_drive", lambda a, b: same)


def test_enough_room_means_no_warning(monkeypatch):
    estimate = sizing.estimate_capture(200, "JPEG", 100, sizing.REFERENCE_PIXELS, True, True)
    fake_free(monkeypatch, {"D:/caps": estimate.peak * 2})
    assert sizing.check_space(estimate, "D:/caps") == []


def test_too_little_room_names_the_drive_and_the_numbers(monkeypatch):
    estimate = sizing.estimate_capture(200, "PNG", 100, sizing.REFERENCE_PIXELS, True, True)
    fake_free(monkeypatch, {"D:/caps": estimate.peak})  # exactly the estimate: no spare room
    problems = sizing.check_space(estimate, "D:/caps")
    assert len(problems) == 1 and problems[0].free == estimate.peak
    assert problems[0].needed > estimate.peak  # a little spare room is asked for
    text = sizing.shortfall_text(problems)
    assert "D:/caps" in text and "MB" in text


def test_pictures_and_pdf_on_different_drives_are_checked_separately(monkeypatch):
    estimate = sizing.estimate_capture(400, "PNG", 100, sizing.REFERENCE_PIXELS, True, False)
    fake_free(monkeypatch, {"C:/caps": estimate.images * 2, "E:/pdf": 10 * KB}, same=False)
    problems = sizing.check_space(estimate, "C:/caps", "E:/pdf")
    assert [p.folder for p in problems] == ["E:/pdf"]
    fake_free(monkeypatch, {"C:/caps": estimate.images * 2}, same=True)  # one drive: both count
    assert [p.folder for p in sizing.check_space(estimate, "C:/caps", "C:/pdf")] == ["C:/caps"]


def test_spare_room_is_at_least_the_safety_amount():
    assert sizing.wanted(0) == 0
    assert sizing.wanted(1 * MB) == 1 * MB + sizing.SAFETY_BYTES  # small jobs: fixed spare room
    assert sizing.wanted(10_000 * MB) == int(10_000 * MB * sizing.SAFETY_FACTOR)


def test_single_file_check(monkeypatch):
    monkeypatch.setattr(sizing, "free_bytes", lambda folder: 1 * MB)
    assert sizing.check_single(2 * MB, "D:/shots")[0].free == 1 * MB
    monkeypatch.setattr(sizing, "free_bytes", lambda folder: None)  # unknown: do not nag
    assert sizing.check_single(2 * MB, "D:/shots") == []


def test_free_space_of_a_folder_that_does_not_exist_yet(tmp_path):
    free = sizing.free_bytes(tmp_path / "not" / "there" / "yet")
    assert free is not None and free > 0
    assert sizing.same_drive(tmp_path, tmp_path / "new")


def test_sizes_are_written_in_plain_units():
    assert sizing.format_size(900) == "1 KB"
    assert sizing.format_size(850 * KB) == "850 KB"
    assert sizing.format_size(int(1.5 * MB)) == "1.5 MB"
    assert sizing.format_size(250 * MB) == "250 MB"
    assert sizing.format_size(3 * 1024 * MB) == "3.0 GB"
