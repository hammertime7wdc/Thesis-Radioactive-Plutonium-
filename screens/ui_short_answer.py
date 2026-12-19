import os
import time
import threading
import flet as ft
from utils.utils import (
    BG_COLOR, CARD_BG_COLOR, SECTION_BG_COLOR,
    PRIMARY_BLUE, PRIMARY_BLUE_DARK, PRIMARY_BLUE_LIGHT,
    TEXT_PRIMARY, TEXT_SECONDARY, TEXT_TERTIARY, TEXT_WHITE,
    BORDER_COLOR, BORDER_COLOR_DARK,
    BUTTON_PRIMARY_BG, BUTTON_PRIMARY_TEXT, BUTTON_SECONDARY_BG, BUTTON_SECONDARY_TEXT, BUTTON_SECONDARY_BORDER,
    INPUT_BG, INPUT_BORDER, INPUT_TEXT, INPUT_HINT,
    UPLOAD_BG, UPLOAD_BORDER, UPLOAD_TEXT, ERROR
)
from widgets.loading_components import EvaluationProgressDialog
from widgets.snackbar import show_snackbar
from core.pdf_processor import PDFProcessor
from core.embeddings import EmbeddingGenerator
from core.evaluation import Evaluator
from services.supabase_client import get_supabase_client
from services.session_manager import get_current_user

# --- Model config -----------------------------------------------------
# Adjust these to wherever the trained artifacts actually live relative
# to the app's working directory.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # up from screens/
MODEL_WEIGHTS_PATH = os.path.join(_PROJECT_ROOT, "qualcheck_short_answers", "qualcheck_short_answers_final.safetensors")
MODEL_META_PATH = os.path.join(_PROJECT_ROOT, "qualcheck_short_answers", "qualcheck_short_answers_final_meta.json")
MAX_PDF_FILES = 40

# Loaded lazily on first evaluation so the app doesn't pay model-load cost
# (and doesn't crash on screens that never evaluate) at import time.
_embedding_generator = None
_evaluator = None
_pdf_processor = PDFProcessor()


def _get_evaluator():
    global _embedding_generator, _evaluator
    if _evaluator is None:
        _embedding_generator = EmbeddingGenerator(model_dir=MODEL_WEIGHTS_PATH, max_len=128)
        _evaluator = Evaluator(embedding_generator=_embedding_generator, meta_path=MODEL_META_PATH)
    return _evaluator


def main(page: ft.Page, nav=None):
    page.title = "QualCheck Evaluation - Short Answer"
    page.scroll = ft.ScrollMode.AUTO

    current_user = get_current_user()
    if not current_user:
        if nav and hasattr(nav, "navigate_to_login"):
            nav.navigate_to_login()
        return

    user_identity = getattr(current_user, "user", current_user)
    user_id = getattr(user_identity, "id", None)

    # Only create app bar if not in evaluation mode (navigation handles it)
    if not nav or not nav.is_evaluation_mode:
        # --- App Bar ---
        logo = ft.Container(
            content=ft.Text("Q", size=20, weight=ft.FontWeight.BOLD, color=TEXT_WHITE),
            bgcolor=PRIMARY_BLUE,
            width=36,
            height=36,
            border_radius=8,
            alignment=ft.alignment.center,
        )

        brand = ft.Column(
            [
                ft.Text("QualCheck", size=16, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                ft.Text("Rubric-Guided Semantic Evaluation System", size=10, color=TEXT_SECONDARY),
            ],
            spacing=2,
            alignment=ft.MainAxisAlignment.CENTER,
        )

        app_bar = ft.AppBar(
            leading=ft.Row([ft.Container(width=12), logo, ft.Container(width=12), brand], alignment=ft.MainAxisAlignment.CENTER),
            leading_width=320,
            bgcolor=CARD_BG_COLOR,
            toolbar_height=70,
            center_title=False,
            title=ft.Row(
                [
                    ft.Container(width=20),
                    ft.ElevatedButton("New Evaluation", icon=ft.Icons.ADD, bgcolor=BUTTON_PRIMARY_BG, color=BUTTON_PRIMARY_TEXT),
                    ft.Container(width=10),
                    ft.ElevatedButton("Dashboard", icon=ft.Icons.DASHBOARD),
                ]
            ),
            actions=[
                ft.Row(
                    [
                        ft.IconButton(ft.Icons.LOGOUT, tooltip="Logout", icon_color=TEXT_PRIMARY, on_click=lambda e: nav.logout() if nav and hasattr(nav, "logout") else (nav.navigate_to_login() if nav else None)),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.Container(width=12),
            ],
        )

        page.appbar = app_bar

    # --- Output Type Section ---
    output_type_label = ft.Text("Output Type", size=16, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY)

    def on_short_answer(e):
        if nav:
            nav.navigate_to_short_answer()
    
    def on_essay(e):
        if nav:
            nav.navigate_to_essay()
    
    def on_code_report(e):
        if nav:
            nav.navigate_to_code_report()

    def output_type_button(label: str, selected: bool, on_click):
        return ft.ElevatedButton(
            content=ft.Text(
                label,
                color=PRIMARY_BLUE if selected else TEXT_PRIMARY,
                weight=ft.FontWeight.BOLD if selected else ft.FontWeight.W_500,
            ),
            height=40,
            style=ft.ButtonStyle(
                bgcolor="#eff6ff" if selected else "#ffffff",
                shape=ft.RoundedRectangleBorder(radius=8),
                side=ft.BorderSide(1, PRIMARY_BLUE if selected else BORDER_COLOR),
                elevation=0,
            ),
            on_click=on_click,
        )

    output_type_buttons = ft.Row(
        [
            output_type_button("Short Answer", True, on_short_answer),
            output_type_button("Essay", False, on_essay),
            output_type_button("Code Report", False, on_code_report),
        ],
        spacing=10,
    )

    output_type_section = ft.Container(
        content=ft.Column(
            [output_type_label, ft.Container(height=10), output_type_buttons],
            spacing=0,
        ),
        padding=ft.padding.all(20),
        bgcolor=CARD_BG_COLOR,
        border_radius=12,
        border=ft.border.all(1, BORDER_COLOR),
    )

    # --- Academic Prompt Section ---
    prompt_label = ft.Text("Academic Prompt / Question", size=14, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY)
    prompt_field = ft.TextField(
        hint_text="Enter the academic prompt or question here...",
        multiline=True,
        min_lines=3,
        max_lines=6,
        bgcolor=INPUT_BG,
        border_color=INPUT_BORDER,
        text_size=13,
        color=INPUT_TEXT,
        hint_style=ft.TextStyle(color=INPUT_HINT),
        content_padding=ft.padding.all(12),
    )

    prompt_section = ft.Container(
        content=ft.Column([prompt_label, ft.Container(height=8), prompt_field], spacing=0),
        padding=ft.padding.all(20),
        bgcolor=CARD_BG_COLOR,
        border_radius=12,
        border=ft.border.all(1, BORDER_COLOR),
    )

    # --- Rubric Descriptor Section ---
    rubric_label = ft.Text("Rubric Descriptor", size=14, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY)
    rubric_subtitle = ft.Text(
        "Define expectations for each criterion — applied to every submitted response",
        size=12,
        color=TEXT_SECONDARY,
    )

    def criterion_badge(number: str, text: str):
        return ft.Row(
            [
                ft.Container(
                    content=ft.Text(number, size=11, weight=ft.FontWeight.BOLD, color=TEXT_WHITE),
                    width=20,
                    height=20,
                    border_radius=10,
                    bgcolor=PRIMARY_BLUE,
                    alignment=ft.alignment.center,
                ),
                ft.Container(width=8),
                ft.Text(text, size=13, weight=ft.FontWeight.W_500, color=TEXT_PRIMARY),
            ],
            spacing=0,
        )

    criterion1_label = criterion_badge("1", "Accuracy of Answer")
    criterion1_field = ft.TextField(
        hint_text="Define accuracy expectations...",
        multiline=True,
        min_lines=2,
        max_lines=4,
        bgcolor=INPUT_BG,
        border_color=INPUT_BORDER,
        text_size=13,
        color=INPUT_TEXT,
        hint_style=ft.TextStyle(color=INPUT_HINT),
        content_padding=ft.padding.all(10),
    )

    criterion2_label = criterion_badge("2", "Key Concept")
    criterion2_field = ft.TextField(
        hint_text="Define key concept expectations...",
        multiline=True,
        min_lines=2,
        max_lines=4,
        bgcolor=INPUT_BG,
        border_color=INPUT_BORDER,
        text_size=13,
        color=INPUT_TEXT,
        hint_style=ft.TextStyle(color=INPUT_HINT),
        content_padding=ft.padding.all(10),
    )

    criterion3_label = criterion_badge("3", "Clarity")
    criterion3_field = ft.TextField(
        hint_text="Define clarity expectations...",
        multiline=True,
        min_lines=2,
        max_lines=4,
        bgcolor=INPUT_BG,
        border_color=INPUT_BORDER,
        text_size=13,
        color=INPUT_TEXT,
        hint_style=ft.TextStyle(color=INPUT_HINT),
        content_padding=ft.padding.all(10),
    )

    rubric_section = ft.Container(
        content=ft.Column(
            [
                rubric_label,
                ft.Container(height=4),
                rubric_subtitle,
                ft.Container(height=12),
                criterion1_label,
                ft.Container(height=6),
                criterion1_field,
                ft.Container(height=12),
                criterion2_label,
                ft.Container(height=6),
                criterion2_field,
                ft.Container(height=12),
                criterion3_label,
                ft.Container(height=6),
                criterion3_field,
            ],
            spacing=0,
        ),
        padding=ft.padding.all(20),
        bgcolor=CARD_BG_COLOR,
        border_radius=12,
        border=ft.border.all(1, BORDER_COLOR),
    )

    # --- Student Responses Section ---
    typed_response_label = ft.Text(
        "Typed Short Answer",
        size=14,
        weight=ft.FontWeight.W_600,
        color=TEXT_PRIMARY,
    )
    typed_response_field = ft.TextField(
        hint_text="Type or paste one short answer here...",
        multiline=True,
        min_lines=4,
        max_lines=8,
        bgcolor=INPUT_BG,
        border_color=INPUT_BORDER,
        text_size=13,
        color=INPUT_TEXT,
        hint_style=ft.TextStyle(color=INPUT_HINT),
        content_padding=ft.padding.all(12),
    )

    responses_label = ft.Row(
        [
            ft.Text("Student Responses", size=14, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
            ft.Container(width=8),
            ft.Icon(ft.Icons.GROUP_OUTLINED, size=14, color=TEXT_TERTIARY),
            ft.Container(width=4),
            ft.Text("PDF per student", size=12, color=TEXT_TERTIARY),
        ],
        spacing=0,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )
    responses_subtitle = ft.Text(
        "Upload one PDF per student — all will be evaluated against the same rubric",
        size=12,
        color=TEXT_SECONDARY,
    )

    # Holds {"name": str, "path": str} for each selected PDF
    selected_files: list = []
    file_count_label = ft.Text(
        f"0/{MAX_PDF_FILES} PDFs selected",
        size=12,
        color=TEXT_TERTIARY,
    )

    selected_files_list = ft.Column(spacing=4)

    def render_selected_files():
        file_count_label.value = f"{len(selected_files)}/{MAX_PDF_FILES} PDFs selected"
        selected_files_list.controls.clear()
        for f in selected_files:
            def make_remove_handler(target=f):
                def remove_file(e):
                    if target in selected_files:
                        selected_files.remove(target)
                    render_selected_files()
                    update_evaluate_button_state()
                    selected_files_list.update()
                    page.update()
                return remove_file

            selected_files_list.controls.append(
                ft.Row(
                    [
                        ft.Icon(ft.Icons.DESCRIPTION_OUTLINED, size=14, color=TEXT_SECONDARY),
                        ft.Text(f["name"], size=12, color=TEXT_PRIMARY, expand=True),
                        ft.IconButton(
                            icon=ft.Icons.CLOSE,
                            icon_size=14,
                            icon_color=TEXT_SECONDARY,
                            tooltip="Remove file",
                            on_click=make_remove_handler(),
                        ),
                    ],
                    spacing=6,
                )
            )

    def on_files_picked(e: ft.FilePickerResultEvent):
        if e.files:
            rejected_count = 0
            for f in e.files:
                if f.path and not any(sf["path"] == f.path for sf in selected_files):
                    if len(selected_files) >= MAX_PDF_FILES:
                        rejected_count += 1
                        continue
                    selected_files.append({"name": f.name, "path": f.path})
            if rejected_count:
                show_snackbar(
                    page,
                    f"Oops! You can't upload more than {MAX_PDF_FILES} PDF files per evaluation.",
                    ERROR,
                )
            render_selected_files()
            update_evaluate_button_state()
            selected_files_list.update()
            page.update()

    file_picker = ft.FilePicker(on_result=on_files_picked)
    page.overlay.append(file_picker)

    def open_file_picker(e):
        file_picker.pick_files(
            dialog_title="Select student PDFs",
            allow_multiple=True,
            allowed_extensions=["pdf"],
        )

    upload_area = ft.Container(
        content=ft.Column(
            [
                ft.Icon(ft.Icons.CLOUD_UPLOAD, size=48, color=UPLOAD_TEXT),
                ft.Container(height=12),
                ft.Text("Click here to select one or more PDF files.", size=14, color=UPLOAD_TEXT),
                ft.Container(height=4),
                ft.Text(f"Up to {MAX_PDF_FILES} PDFs — one per student", size=12, color=UPLOAD_TEXT),
            ],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        bgcolor=UPLOAD_BG,
        border=ft.border.all(2, UPLOAD_BORDER),
        border_radius=12,
        padding=ft.padding.symmetric(vertical=40, horizontal=20),
        alignment=ft.alignment.center,
        on_click=open_file_picker,
        ink=True,
    )

    responses_section = ft.Container(
        content=ft.Column(
            [
                responses_label,
                ft.Container(height=4),
                ft.Text(
                    "A typed answer or PDF submission is enough to evaluate. If both are provided, they are evaluated separately.",
                    size=12,
                    color=TEXT_SECONDARY,
                ),
                ft.Container(height=12),
                typed_response_label,
                ft.Container(height=6),
                typed_response_field,
                ft.Container(height=16),
                ft.Divider(height=1, color=BORDER_COLOR),
                ft.Container(height=12),
                ft.Text("PDF Responses", size=14, weight=ft.FontWeight.W_600, color=TEXT_PRIMARY),
                ft.Container(height=4),
                responses_subtitle,
                file_count_label,
                ft.Container(height=12),
                upload_area,
                ft.Container(height=10),
                selected_files_list,
            ],
            spacing=0,
        ),
        padding=ft.padding.all(20),
        bgcolor=CARD_BG_COLOR,
        border_radius=12,
        border=ft.border.all(1, BORDER_COLOR),
    )

    # --- Evaluate Button ---
    def on_evaluate(e):
        typed_response = (typed_response_field.value or "").strip()
        has_submission = bool(selected_files) or bool(typed_response)
        if not has_submission:
            return

        rubric = [
            ("Accuracy of Answer", criterion1_field.value),
            ("Key Concept", criterion2_field.value),
            ("Clarity", criterion3_field.value),
        ]
        rubric_criteria = {name: desc for name, desc in rubric}
        question_text = (prompt_field.value or "").strip()

        evaluate_btn.disabled = True
        evaluate_btn.content = ft.Row(
            [ft.ProgressRing(width=16, height=16, stroke_width=2, color=BUTTON_PRIMARY_TEXT),
             ft.Text("Evaluating...", size=15, weight=ft.FontWeight.BOLD)],
            alignment=ft.MainAxisAlignment.CENTER,
            spacing=8,
        )
        evaluate_btn.update()

        progress_dialog = EvaluationProgressDialog(
            title="Evaluating Short Answers",
            subtitle="BERT Semantic Evaluation in progress...",
        )
        progress_dialog.open(page)

        def refresh_evaluate_button():
            evaluate_btn.disabled = False
            evaluate_btn.content = ft.Row(
                [ft.Text("> Evaluate Response", size=15, weight=ft.FontWeight.BOLD)],
                alignment=ft.MainAxisAlignment.CENTER,
            )
            try:
                evaluate_btn.update()
            except Exception:
                pass

        def run_evaluation_task():
            try:
                progress_dialog.update_progress(
                    status="Initializing evaluation model...",
                    detail="Loading neural network weights...",
                    progress_pct=None,
                )
                evaluator = _get_evaluator()
                supabase = get_supabase_client()

                submissions = [
                    {"kind": "typed", "name": "Typed short answer", "response": typed_response}
                ] if typed_response else []
                submissions.extend(
                    {"kind": "pdf", "name": f.get("name", "Document"), "file": f}
                    for f in selected_files
                )

                results = []
                total_submissions = len(submissions)
                for idx, submission in enumerate(submissions):
                    file_name = submission["name"]
                    pct = idx / total_submissions
                    progress_dialog.update_progress(
                        status=f"Evaluating response {idx + 1} of {total_submissions}",
                        detail=file_name,
                        progress_pct=pct,
                    )

                    if submission["kind"] == "typed":
                        response_text = submission["response"]
                        source_name = "Typed short answer"
                        source_path = None
                    else:
                        source_file = submission["file"]
                        response_text = _pdf_processor.extract_text(source_file["path"])
                        source_name = source_file["name"]
                        source_path = source_file["path"]

                    scores = evaluator.evaluate_combined(
                        question=question_text,
                        student_response=response_text,
                        rubric_criteria=rubric_criteria,
                    )

                    overall_similarity = evaluator.calculate_overall_score(scores)
                    overall_pct = max(0.0, min(100.0, overall_similarity * 100))
                    classification = evaluator.classify(overall_similarity)

                    result_record = {
                        "name": os.path.splitext(source_name)[0],
                        "file": source_name,
                        "file_path": source_path,
                        "score": overall_pct,
                        "similarity_score": overall_similarity,
                        "classification": classification,
                        "criteria": [
                            (name, round(max(0.0, min(100.0, v["similarity"] * 100))))
                            for name, v in scores.items()
                        ],
                    }

                    results.append(result_record)

                    if user_id:
                        try:
                            supabase.table("evaluations").insert(
                                {
                                    "user_id": user_id,
                                    "prompt": question_text,
                                    "rubric_id": None,
                                    "output_type": "short_answer",
                                    "similarity_score": overall_similarity,
                                    "classification": classification,
                                    "file_name": source_name,
                                    "file_path": source_path,
                                    "criterion_scores": {
                                        name: round(v["similarity"], 4) for name, v in scores.items()
                                    },
                                    "rubric_details": [
                                        {"name": name, "description": description}
                                        for name, description in rubric
                                    ],
                                }
                            ).execute()
                        except Exception as db_error:
                            print(f"Failed to save short answer evaluation for {source_name}: {db_error}")

                progress_dialog.update_progress(
                    status="Finalizing results...",
                    detail="Preparing evaluation summary...",
                    progress_pct=1.0,
                )
                time.sleep(0.3)
                progress_dialog.close()

                if nav and hasattr(nav, "navigate_to_student_result"):
                    nav.navigate_to_student_result(
                        results, prompt_field.value, rubric, output_type_label="Short Answer",
                        theta1=evaluator.theta1, theta2=evaluator.theta2,
                    )
            except Exception as ex:
                print(f"Evaluation error: {ex}")
                progress_dialog.close()
                refresh_evaluate_button()
                page.snack_bar = ft.SnackBar(
                    content=ft.Text(f"Evaluation failed: {str(ex)}", color=ft.Colors.WHITE),
                    bgcolor=ERROR,
                )
                page.snack_bar.open = True
                page.update()
            finally:
                refresh_evaluate_button()

        threading.Thread(target=run_evaluation_task, daemon=True).start()

    DISABLED_BG = "#cbd5e1"
    DISABLED_TEXT = "#f8fafc"

    evaluate_btn = ft.ElevatedButton(
        content=ft.Row(
            [ft.Text("> Evaluate Response", size=15, weight=ft.FontWeight.BOLD)],
            alignment=ft.MainAxisAlignment.CENTER,
        ),
        width=200,
        height=48,
        disabled=True,
        style=ft.ButtonStyle(
            bgcolor=DISABLED_BG,
            color=DISABLED_TEXT,
            shape=ft.RoundedRectangleBorder(radius=8),
        ),
        on_click=on_evaluate,
    )

    def update_evaluate_button_state(e=None):
        has_submission = bool(selected_files) or bool((typed_response_field.value or "").strip())
        is_valid = bool(
            (prompt_field.value or "").strip()
            and (criterion1_field.value or "").strip()
            and (criterion2_field.value or "").strip()
            and (criterion3_field.value or "").strip()
            and has_submission
        )
        evaluate_btn.disabled = not is_valid
        evaluate_btn.style = ft.ButtonStyle(
            bgcolor=BUTTON_PRIMARY_BG if is_valid else DISABLED_BG,
            color=BUTTON_PRIMARY_TEXT if is_valid else DISABLED_TEXT,
            shape=ft.RoundedRectangleBorder(radius=8),
        )
        evaluate_btn.update()

    prompt_field.on_change = update_evaluate_button_state
    criterion1_field.on_change = update_evaluate_button_state
    criterion2_field.on_change = update_evaluate_button_state
    criterion3_field.on_change = update_evaluate_button_state
    typed_response_field.on_change = update_evaluate_button_state

    evaluate_instruction = ft.Text(
        "Complete all rubric criteria and enter a prompt. Each typed answer and PDF is evaluated separately.",
        size=12,
        color=TEXT_SECONDARY,
    )

    # --- How It Works Section ---
    how_it_works_label = ft.Text("How it works:", size=14, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY)
    how_it_works_content = ft.Column(
        [
            ft.Text("• Each student PDF is extracted and encoded into BERT semantic vectors", size=12, color=TEXT_SECONDARY),
            ft.Text("• Cosine similarity is calculated per rubric criterion for every response", size=12, color=TEXT_SECONDARY),
            ft.Text("• Each student receives an independent classification — results are saved to your dashboard", size=12, color=TEXT_SECONDARY),
        ],
        spacing=4,
    )

    how_it_works_section = ft.Container(
        content=ft.Column([how_it_works_label, ft.Container(height=8), how_it_works_content], spacing=0),
        padding=ft.padding.all(16),
        bgcolor=SECTION_BG_COLOR,
        border_radius=8,
        border=ft.border.all(1, BORDER_COLOR),
    )

    evaluate_section = ft.Column(
        [evaluate_btn, ft.Container(height=8), evaluate_instruction, ft.Container(height=16), how_it_works_section],
        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
    )

    # --- Main Content ---
    main_title = ft.Text("Evaluate Academic Response", size=24, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY)

    main_content = ft.Container(
        content=ft.Column(
            [
                main_title,
                ft.Container(height=24),
                output_type_section,
                ft.Container(height=20),
                prompt_section,
                ft.Container(height=20),
                rubric_section,
                ft.Container(height=20),
                responses_section,
                ft.Container(height=24),
                evaluate_section,
                ft.Container(height=40),
            ],
            spacing=0,
        ),
        padding=ft.padding.symmetric(horizontal=32, vertical=24),
    )

    # --- Page Layout ---
    if nav:
        nav.main_content = main_content
    else:
        page.add(main_content)


if __name__ == "__main__":
    ft.app(target=main)