import io
import tempfile
from pathlib import Path

import streamlit as st

# นำเข้าฟังก์ชันสร้าง PDF 25 หน้าจากไฟล์ worksheet_generator.py
from worksheet_generator import (
    ANIMALS_COLOR_DIR,
    OUTPUT_PDF,
    build_25_page_specs,
    generate_25_page_worksheet,
    scan_color_animal_files,
)

st.set_page_config(
    page_title="25-Page Math Worksheet Studio",
    page_icon="🐾",
    layout="wide",
)


def render_pdf_pages_to_images(pdf_bytes: bytes) -> list[bytes]:
    """แปลงหน้า PDF เป็นรูปภาพ PNG เพื่อแสดงตัวอย่างบนหน้าเว็บ (รองรับ pymupdf หรือ pdf2image)"""
    images: list[bytes] = []

    # วิธีที่ 1: ใช้ PyMuPDF (fitz) หากติดตั้งไว้
    try:
        import fitz  # type: ignore

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        for page in doc:
            pix = page.get_pixmap(dpi=150)
            images.append(pix.tobytes("png"))
        doc.close()
        return images
    except Exception:
        pass

    # วิธีที่ 2: ใช้ pdf2image หากติดตั้งไว้
    try:
        from pdf2image import convert_from_bytes  # type: ignore

        pil_pages = convert_from_bytes(pdf_bytes, dpi=150)
        for img in pil_pages:
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            images.append(buf.getvalue())
        return images
    except Exception:
        pass

    return images


def main():
    st.title("🐾 25-Page Math Worksheet Generator (Unique Layouts)")
    st.caption(
        "สร้างใบงานคณิตศาสตร์ภาษาอังกฤษ 25 หน้า รูปแบบไม่ซ้ำกันทุกหน้า "
        "ไม่ซ้ำภาพในหน้าเดียวกัน และมีกล่องเขียนคำตอบ"
    )

    specs = build_25_page_specs()
    color_files = scan_color_animal_files()

    with st.sidebar:
        st.header("⚙️ ตั้งค่าการสร้างใบงาน")
        seed = st.number_input(
            "Random Seed (เปลี่ยนเลขเพื่อสุ่มภาพ/โจทย์ใหม่)",
            min_value=1,
            max_value=999999,
            value=2026,
            step=1,
        )

        st.markdown("**โฟลเดอร์รูปภาพหลัก:**")
        st.code(str(ANIMALS_COLOR_DIR), language="text")
        st.info(f"พบไฟล์ภาพในโฟลเดอร์: {len(color_files)} ไฟล์")

        generate_btn = st.button("🚀 สร้างไฟล์ PDF (25 หน้า)", type="primary", use_container_width=True)

    # สร้างหรือโหลดไฟล์ PDF ล่าสุด
    if "pdf_bytes" not in st.session_state or generate_btn:
        with st.spinner("กำลังสร้างใบงานคณิตศาสตร์ 25 หน้า..."):
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_pdf = Path(tmpdir) / "math_25_pages_unique_layouts_en.pdf"
                generate_25_page_worksheet(output_path=tmp_pdf, seed=int(seed))
                pdf_bytes = tmp_pdf.read_bytes()

                # บันทึกสำเนาลงเครื่องหากมีโฟลเดอร์ output
                try:
                    OUTPUT_PDF.parent.mkdir(parents=True, exist_ok=True)
                    OUTPUT_PDF.write_bytes(pdf_bytes)
                except Exception:
                    pass

            st.session_state["pdf_bytes"] = pdf_bytes
            st.session_state["preview_images"] = render_pdf_pages_to_images(pdf_bytes)
            st.session_state["active_seed"] = int(seed)

    pdf_bytes = st.session_state["pdf_bytes"]
    preview_images: list[bytes] = st.session_state.get("preview_images", [])

    # ปุ่มดาวน์โหลด PDF
    col_dl, col_info = st.columns([1.4, 2.6])
    with col_dl:
        st.download_button(
            label="📥 ดาวน์โหลด PDF ทั้ง 25 หน้า",
            data=pdf_bytes,
            file_name=f"math_25_pages_seed_{st.session_state.get('active_seed', seed)}.pdf",
            mime="application/pdf",
            type="primary",
            use_container_width=True,
        )
    with col_info:
        st.success(f"พร้อมดาวน์โหลดแล้ว ({len(pdf_bytes):,} bytes) — Seed ปัจจุบัน: {st.session_state.get('active_seed', seed)}")

    st.divider()

    # แสดงตารางสรุปหัวข้อทั้ง 25 หน้า
    with st.expander("📋 ดูสารบัญหัวข้อและรูปแบบทั้ง 25 หน้า", expanded=False):
        st.dataframe(
            [
                {
                    "Page": s.page_num,
                    "Topic": s.topic,
                    "Title": s.title,
                    "Layout ID": s.layout_id,
                }
                for s in specs
            ],
            use_container_width=True,
            hide_index=True,
        )

    # ส่วนดูตัวอย่างแต่ละหน้าบนหน้าเว็บ
    st.subheader("👁️ ตัวอย่างหน้าใบงาน (Page Preview)")
    page_num = st.slider("เลือกหน้าที่ต้องการดูตัวอย่าง", min_value=1, max_value=25, value=1)
    current_spec = specs[page_num - 1]

    st.markdown(
        f"**หน้า {current_spec.page_num}/25** | **หัวข้อ:** `{current_spec.title}` "
        f"| **Layout ID:** `{current_spec.layout_id}`"
    )
    st.caption(current_spec.instruction)

    if preview_images and len(preview_images) >= page_num:
        st.image(
            preview_images[page_num - 1],
            caption=f"Page {page_num}: {current_spec.title}",
            use_container_width=True,
        )
    else:
        st.warning(
            "ยังไม่สามารถเรนเดอร์ภาพตัวอย่างหน้า PDF ได้ในสภาพแวดล้อมนี้ "
            "(แนะนำให้ติดตั้ง `pymupdf` เพิ่มใน `requirements.txt`) แต่ยังสามารถกดปุ่มดาวน์โหลดไฟล์ PDF ได้ตามปกติ"
        )


if __name__ == "__main__":
    main()
