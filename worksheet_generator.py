import copy
import io
import math
import random
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas


APP_DIR = Path(__file__).resolve().parent
SDCARD_DIR = Path("/sdcard/worksheet_factory")
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}

GRADE_LEVELS = {
    "Pre-K (Ages 3-4)": {"min_n": 1, "max_n": 5, "max_add": 5, "grade_tag": "Pre-K"},
    "Kindergarten (Ages 5-6)": {"min_n": 1, "max_n": 10, "max_add": 10, "grade_tag": "Kindergarten"},
    "Grade 1 (Ages 6-7)": {"min_n": 1, "max_n": 15, "max_add": 15, "grade_tag": "Grade 1"},
    "Grade 2 (Ages 7-8)": {"min_n": 2, "max_n": 20, "max_add": 20, "grade_tag": "Grade 2"},
    "Grade 3 (Ages 8-9)": {"min_n": 3, "max_n": 25, "max_add": 25, "grade_tag": "Grade 3"},
}


def _build_30_topics_for_grade(grade_tag: str) -> dict[str, tuple[str, str, str]]:
    if grade_tag == "Pre-K":
        specs = [
            ("Count Objects 1–5", "Count the pictures in each box and write the number.", "count_box"),
            ("Match Pictures to Numbers", "Count the pictures on the left and draw a line to the matching number.", "match_num"),
            ("Compare Group Sizes", "Compare Left and Right picture groups and write > or <.", "compare_sym"),
            ("Find the Bigger Group", "Count both groups and write the larger number.", "pick_max"),
            ("Find the Smaller Group", "Count both groups and write the smaller number.", "pick_min"),
            ("AB Picture Patterns", "Look at the AB pattern and circle A, B, or C for what comes next.", "pattern_abc"),
            ("ABB Picture Patterns", "Look at the ABB pattern and circle A, B, or C for what comes next.", "pattern_abc"),
            ("AAB Picture Patterns", "Look at the AAB pattern and circle A, B, or C for what comes next.", "pattern_abc"),
            ("Add Within 5", "Count both picture groups together and write the sum.", "add_row"),
            ("Take Away Within 5", "Start with the first group, take away the second, and write what is left.", "sub_row"),
            ("One More Object", "Add 1 to the starting number and write the answer in the box.", "step_one_more"),
            ("One Less Object", "Subtract 1 from the starting number and write the answer in the box.", "step_one_less"),
            ("Same Number Pairs", "Compare both sides and write = when equal or > / <.", "compare_sym"),
            ("Count & Add 1 More", "Add 1 to the number and write the answer in the box.", "step_one_more"),
            ("Count & Take 1 Away", "Subtract 1 from the number and write the answer in the box.", "step_one_less"),
            ("Picture Value Key (1–3)", "Use the picture values at the top to solve each box.", "value_grid"),
            ("Missing Number Before", "Write the number that comes right before in the box.", "missing_before"),
            ("Missing Number After", "Write the number that comes right after in the box.", "missing_after"),
            ("Shape & Picture Pairs", "Match each picture group on the left to its matching set on the right.", "match_pair"),
            ("Sort More vs. Less", "Compare Left and Right sets and write > or <.", "compare_sym"),
            ("Count & Circle Next", "Follow the repeating picture order and circle A, B, or C.", "pattern_abc"),
            ("Put Together Sets", "Add the two small picture groups and write the total.", "add_row"),
            ("Left Over Objects", "Subtract the second group from the first and write what remains.", "sub_row"),
            ("Double the Small Group", "Add the picture group to itself and write the total.", "double_add"),
            ("Compare Small Groups", "Compare Left and Right groups and write >, <, or =.", "compare_sym"),
            ("Complete the Sequence", "Look at the pattern and circle the picture choice (A, B, or C).", "pattern_abc"),
            ("Count by 1s Grid", "Count the pictures in each grid box and write the count.", "count_box"),
            ("Match Quantities", "Draw a line from each left picture set to its matching number.", "match_num"),
            ("Easy Sum Boxes", "Add both groups of pictures and write the sum in the box.", "add_row"),
            ("Mixed Pre-K Number Check", "Count the pictures in each box and write the number.", "count_box"),
        ]
    elif grade_tag == "Kindergarten":
        specs = [
            ("Counting & Cardinality (1–10)", "Count the pictures in each box and write the number.", "count_box"),
            ("Comparing Groups (>, <, =)", "Count both sides and write >, <, or = in the middle box.", "compare_sym"),
            ("Match Pictures to Numbers", "Count the pictures on the left and draw a line to the matching number.", "match_num"),
            ("Greater Number Box", "Count both groups and write the greater number.", "pick_max"),
            ("Less Number Box", "Count both groups and write the smaller number.", "pick_min"),
            ("Picture Addition to 10", "Count and add both picture groups together, then write the sum.", "add_row"),
            ("Picture Subtraction Within 10", "Start with the first group, take away the second, and write what is left.", "sub_row"),
            ("Picture Patterns (A, B, C)", "Look at the pattern and circle the picture choice (A, B, or C) that comes next.", "pattern_abc"),
            ("Picture Value Grid", "Use the picture values at the top to solve each box.", "value_grid"),
            ("Picture Addition Within 10", "Add both picture groups together and write the sum.", "add_row"),
            ("Take Apart Within 10", "Start with the first group, take away the second, and write what is left.", "sub_row"),
            ("Number After Check", "Write the number that comes right after in the box.", "missing_after"),
            ("Number Before Check", "Write the number that comes right before in the box.", "missing_before"),
            ("Count & Compare Sets", "Compare Left and Right groups and write >, <, or =.", "compare_sym"),
            ("Simple Addition Within 10", "Add the two numbers and write the sum in the box.", "num_step_add"),
            ("Simple Subtraction Within 10", "Subtract the second number from the first and write the answer in the box.", "num_step_sub"),
            ("Doubles Within 10", "Add the picture group to itself and write the sum.", "double_add"),
            ("1 More Than Number", "Add 1 to the number and write the answer in the box.", "step_one_more"),
            ("1 Less Than Number", "Subtract 1 from the number and write the answer in the box.", "step_one_less"),
            ("Matching Sets to Digits", "Draw a line from each group on the left to its matching number.", "match_num"),
            ("Which Group Has More?", "Count both groups and write the greater number.", "pick_max"),
            ("Which Group Has Fewer?", "Count both groups and write the smaller number.", "pick_min"),
            ("Repeating Visual Patterns", "Follow the pattern and circle A, B, or C for the next picture.", "pattern_abc"),
            ("Picture Value Sums & Diffs", "Use the picture values at the top to solve each box.", "value_grid"),
            ("Picture Addition Facts Within 10", "Add both picture groups together and write the sum.", "add_row"),
            ("Minus 1 / Minus 2 Facts", "Start with the first group, take away the second, and write what is left.", "sub_row"),
            ("Equal or Not Equal", "Compare both sides and write >, <, or =.", "compare_sym"),
            ("Find Missing Number (+)", "Write the missing number in the box to complete the addition.", "missing_add_part"),
            ("Find Missing Number (-)", "Write the missing number in the box to complete the subtraction.", "missing_sub_part"),
