import io
import tempfile
from pathlib import Path

import streamlit as st

from worksheet_generator import (
    APP_DIR,
    DEFAULT_OUTPUT_PDF,
    SDCARD_DIR,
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
    """Convert PDF pages into PNG byte arrays for browser preview."""
    images: list[bytes] = []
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
    st.title("🐾 25-Page Math Worksheet Generator")
    st.caption(
        "English Math Worksheets (25 Pages) • Unique Layout Every Page • "
        "No Repeated Image on the Same Page • Answer Boxes Included"
    )

    specs = build_25_page_specs()

    with st.sidebar:
        st.header("⚙️ Settings & Uploads")
        seed = st.number_input(
            "Random Seed",
            min_value=1,
            max_value=999999,
            value=2026,
            step=1,
        )

        st.subheader("🖼️ Upload Animal Images (Optional)")
        uploaded_images = st.file_uploader(
            "Upload PNG/JPG/WEBP images",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
        )

        st.subheader("🔤 Upload Font (.ttf) (Optional)")
        uploaded_font = st.file_uploader(
            "Upload .ttf font file",
            type=["ttf"],
            accept_multiple_files=False,
        )

        detected_files = scan_color_animal_files()
        total_images = len(detected_files) + (len(uploaded_images) if uploaded_images else 0)
        st.info(
            f"Repo/Local images: {len(detected_files)} | "
            f"Uploaded images: {len(uploaded_images) if uploaded_images else 0} | "
            f"Total available: {total_images}"
        )
        st.caption(
            f"Checked folders: `{APP_DIR / 'assets/animals/color'}` & `{SDCARD_DIR / 'assets/animals/color'}`"
        )

        generate_btn = st.button("🚀 Generate 25-Page PDF", type="primary", use_container_width=True)

    if "pdf_bytes" not in st.session_state or generate_btn:
        with st.spinner("Generating 25-page math worksheet PDF..."):
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_path = Path(tmpdir)
                extra_dirs: list[Path] = []

                if uploaded_images:
                    up_img_dir = tmp_path / "uploaded_color"
                    up_img_dir.mkdir(parents=True, exist_ok=True)
                    for idx, up_img in enumerate(uploaded_images):
                        safe_name = Path(up_img.name).name or f"image_{idx}.png"
                        (up_img_dir / safe_name).write_bytes(up_img.getbuffer())
                    extra_dirs.append(up_img_dir)

                custom_font_file: Path | None = None
                if uploaded_font is not None:
                    safe_font = Path(uploaded_font.name).name or "custom_font.ttf"
                    custom_font_file = tmp_path / safe_font
                    custom_font_file.write_bytes(uploaded_font.getbuffer())

                tmp_pdf = tmp_path / "math_25_pages_unique_layouts_en.pdf"
                generate_25_page_worksheet(
                    output_path=tmp_pdf,
                    seed=int(seed),
                    extra_image_dirs=extra_dirs if extra_dirs else None,
                    custom_font_path=custom_font_file,
                )
                pdf_bytes = tmp_pdf.read_bytes()

                try:
                    DEFAULT_OUTPUT_PDF.parent.mkdir(parents=True, exist_ok=True)
                    DEFAULT_OUTPUT_PDF.write_bytes(pdf_bytes)
                except Exception:
                    pass

            st.session_state["pdf_bytes"] = pdf_bytes
            st.session_state["preview_images"] = render_pdf_pages_to_images(pdf_bytes)
            st.session_state["active_seed"] = int(seed)

    pdf_bytes = st.session_state["pdf_bytes"]
    preview_images: list[bytes] = st.session_state.get("preview_images", [])

    col_dl, col_info = st.columns([1.4, 2.6])
    with col_dl:
        st.download_button(
            label="📥 Download 25-Page PDF",
            data=pdf_bytes,
            file_name=f"math_25_pages_seed_{st.session_state.get('active_seed', seed)}.pdf",
            mime="application/pdf",
            type="primary",
            use_container_width=True,
        )
    with col_info:
        st.success(
            f"PDF Ready ({len(pdf_bytes):,} bytes) • Seed: {st.session_state.get('active_seed', seed)}"
        )

    with st.expander("📋 View 25-Page Outline", expanded=False):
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

    st.subheader("👁️ Page Preview")
    page_num = st.slider("Select Page (1–25)", min_value=1, max_value=25, value=1)
    current_spec = specs[page_num - 1]

    st.markdown(
        f"**Page {current_spec.page_num} / 25** • **Topic:** `{current_spec.title}` • **Layout ID:** `{current_spec.layout_id}`"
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
            "Page image preview could not be rendered in this environment. "
            "Ensure `pymupdf` is listed in `requirements.txt`, or download the PDF directly."
        )


if __name__ == "__main__":
    main()
