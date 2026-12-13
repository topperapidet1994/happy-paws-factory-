... existing code ...
from clone_engine import (
    ClonedPageTemplate,
    clone_worksheet_exact,
    edit_cloned_element,
    mutate_cloned_pages,
    render_cloned_pdf,
)
from worksheet_generator import (
... existing code ...
    base_tpl: ClonedPageTemplate | None = st.session_state.get("cloned_base_tpl")
    cloned_pages: list[ClonedPageTemplate] | None = st.session_state.get("cloned_pages")

    if base_tpl is not None and cloned_pages:
        st.success(f"สถานะ: **{base_tpl.analysis_source}** • ถอดองค์ประกอบได้ **{len(base_tpl.elements)} ชิ้น**")

        # ตัวเลือกหน้าและชิ้นส่วนที่ต้องการแก้ตรง ๆ
        sel_pg_num = st.number_input(
            "เลือกหน้าที่ต้องการแก้ไข",
            min_value=1,
            max_value=len(cloned_pages),
            value=1,
            key="edit_target_page_num",
        )
        target_page_obj = cloned_pages[int(sel_pg_num) - 1]
        el_options = list(range(len(target_page_obj.elements)))

        def _fmt_el(i: int) -> str:
            e = target_page_obj.elements[i]
            preview_txt = e.text or (str(e.num_val) if e.num_val is not None else (e.src[0] if e.src else ""))
            return f"#{i + 1} [{e.el_type}] — {preview_txt[:28]}"

        with st.expander("✏️ แก้ไขข้อความ / ตัวเลข / โจทย์ / รูปภาพ ของชิ้นส่วนที่เลือกโดยตรง", expanded=True):
            chosen_el_idx = st.selectbox("เลือกชิ้นส่วนบนหน้า", el_options, format_func=_fmt_el, key="chosen_el_idx")
            cur_el = target_page_obj.elements[chosen_el_idx]

            c_ed1, c_ed2, c_ed3 = st.columns(3)
            with c_ed1:
                ed_text = st.text_input("แก้ข้อความ / โจทย์ / ตัวเลข", value=cur_el.text, key="ed_el_text")
                ed_fsize = st.number_input("ขนาดตัวอักษร", min_value=7.0, max_value=42.0, value=float(cur_el.font_size), key="ed_el_fsize")
            with c_ed2:
                init_num = int(cur_el.num_val) if cur_el.num_val is not None else 1
                ed_num = st.number_input("ค่าตัวเลข (Number)", min_value=-50, max_value=100, value=init_num, key="ed_el_num")
                ed_cnt = st.number_input("จำนวนรูปในกลุ่ม (Count)", min_value=1, max_value=25, value=int(cur_el.count), key="ed_el_cnt")
            with c_ed3:
                pool_imgs = []
                for _cat_imgs in categories_map.values():
                    pool_imgs.extend(_cat_imgs)
                img_choices = {p.stem: (p.stem, str(p)) for p in pool_imgs}
                if not img_choices:
                    img_choices = {"bear": ("bear", None), "cat": ("cat", None), "dog": ("dog", None)}
                cur_img_key = cur_el.src[0] if (cur_el.src and cur_el.src[0] in img_choices) else next(iter(img_choices.keys()))
                chosen_img_name = st.selectbox("เปลี่ยนรูปภาพของชิ้นนี้", list(img_choices.keys()), index=list(img_choices.keys()).index(cur_img_key), key="ed_el_img")

            b_save_txt, b_save_num, b_save_img = st.columns(3)
            with b_save_txt:
                if st.button("💾 บันทึกข้อความ/ขนาดตัวอักษร", use_container_width=True):
                    cloned_pages[int(sel_pg_num) - 1] = edit_cloned_element(
                        target_page_obj,
                        int(chosen_el_idx),
                        new_text=ed_text,
                        new_count=int(ed_cnt),
                        new_font_size=float(ed_fsize),
                    )
                    st.session_state["cloned_pages"] = cloned_pages
                    st.rerun()
            with b_save_num:
                if st.button("🔢 บันทึกค่าตัวเลขใหม่", use_container_width=True):
                    cloned_pages[int(sel_pg_num) - 1] = edit_cloned_element(
                        target_page_obj,
                        int(chosen_el_idx),
                        new_num_val=int(ed_num),
                        new_count=int(ed_cnt),
                        new_font_size=float(ed_fsize),
                    )
                    st.session_state["cloned_pages"] = cloned_pages
                    st.rerun()
            with b_save_img:
                if st.button("🖼️ เปลี่ยนรูปภาพของชิ้นนี้", use_container_width=True):
                    cloned_pages[int(sel_pg_num) - 1] = edit_cloned_element(
                        target_page_obj,
                        int(chosen_el_idx),
                        new_src=img_choices[chosen_img_name],
                        new_count=int(ed_cnt),
                    )
                    st.session_state["cloned_pages"] = cloned_pages
                    st.rerun()

        # แสดงเทียบซ้าย (ต้นฉบับ) - ขวา (หน้าที่แก้ไข/โคลนแล้ว) ทันที
        first_pdf = render_cloned_pdf([cloned_pages[int(sel_pg_num) - 1]], font_choice=font_choice, custom_font_path=custom_font_path)
        first_pngs = _render_pdf_to_png_bytes_list(first_pdf, zoom=1.35, page_indices=[0])

        cmp_l, cmp_r = st.columns(2)
        with cmp_l:
            st.markdown("#### ต้นฉบับ (Original)")
            if st.session_state.get("cloned_orig_bytes"):
                st.image(st.session_state["cloned_orig_bytes"], use_container_width=True)
        with cmp_r:
            st.markdown(f"#### ผลลัพธ์จริงที่แก้ไขได้ (หน้า {int(sel_pg_num)})")
            if first_pngs:
                st.image(first_pngs[0][1], use_container_width=True)
            else:
                st.info("กดดาวน์โหลด PDF ด้านล่างเพื่อเปิดดูผลลัพธ์ครับ")

        st.divider()
... existing code ...
