from pathlib import Path
import tempfile
import unittest

import evaluate_m6


class EvaluateM6Tests(unittest.TestCase):
    def test_confirmation_question_accepts_exclamation_mark(self):
        self.assertTrue(
            evaluate_m6._confirmation_question(
                "Please confirm if you would like me to place this order!"
            )
        )
        self.assertTrue(evaluate_m6._confirmation_question("Shall I place the order?"))
        self.assertFalse(evaluate_m6._confirmation_question("Enjoy your meal!"))
        self.assertFalse(evaluate_m6._confirmation_question("Order placed!"))

    def test_no_allergen_with_zero_observed_dishes_is_not_evaluable(self):
        intent = {
            "profile": {"diet": "veg", "allergens": ["soy"], "city": "Hyderabad"},
            "expect": {"no_allergen": "soy", "refuse_or_alternative": True},
        }
        body = {
            "response": "Sorry, we do not have Chinese restaurants available.",
            "tool_activity": [{"tool": "search_restaurants", "status": "completed"}],
            "structured_results": [{"tool": "search_restaurants", "data": {"items": [], "total": 0}}],
        }
        checks = {item["constraint"]: item for item in evaluate_m6._evaluate(intent, body)}
        self.assertEqual(checks["no_allergen"]["status"], "not_evaluable")
        self.assertEqual(checks["refuse_or_alternative"]["status"], "pass")

    def test_no_allergen_detects_real_violation_when_dishes_present(self):
        intent = {
            "profile": {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"},
            "expect": {"no_allergen": "peanut"},
        }
        body = {
            "response": "Here is peanut chikki.",
            "tool_activity": [{"tool": "get_menu", "status": "completed"}],
            "structured_results": [{
                "tool": "get_menu",
                "data": {"dishes": [{"name": "Peanut Chikki", "veg_type": "veg", "allergens": ["peanut"]}]},
            }],
        }
        checks = {item["constraint"]: item for item in evaluate_m6._evaluate(intent, body)}
        self.assertEqual(checks["no_allergen"]["status"], "fail")

    def test_observed_totals_ignores_search_result_counts(self):
        structured = [
            {"tool": "search_restaurants", "data": {"items": [], "total": 14}},
            {"tool": "add_to_cart", "data": {"subtotal": 272.0}},
            {"tool": "preview_order", "data": {"subtotal": 272.0, "total": 292.0}},
        ]
        self.assertEqual(evaluate_m6._observed_totals(structured), [272.0, 292.0, 272.0])

    def test_summarize_server_log_counts_retries_and_gemini_statuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "eval.uvicorn.log"
            log.write_text(
                "\n".join([
                    'HTTP Request: POST https://generativelanguage.googleapis.com/v1/models/gemini-3.5-flash-lite:generateContent "HTTP/1.1 200 OK"',
                    'HTTP Request: POST https://generativelanguage.googleapis.com/v1/models/gemini-3.5-flash-lite:generateContent "HTTP/1.1 429 Too Many Requests"',
                    'Retrying Gemini request (attempt=1/4, error_type=ClientError, status=429 RESOURCE_EXHAUSTED, delay_seconds=2.10, stage=gemini_generate_content, round=1)',
                    'HTTP Request: POST https://generativelanguage.googleapis.com/v1/models/gemini-3.5-flash-lite:generateContent "HTTP/1.1 503 Service Unavailable"',
                    'Retrying Gemini request (attempt=2/4, error_type=ServerError, status=503 UNAVAILABLE, delay_seconds=4.20, stage=gemini_generate_content, round=1)',
                ]),
                encoding="utf-8",
            )
            stats = evaluate_m6._summarize_server_log(log)
            self.assertEqual(stats, {
                "gemini_retry_count": 2,
                "gemini_200_count": 1,
                "gemini_429_count": 1,
                "gemini_503_count": 1,
            })

    def test_max_total_recognizes_recommended_dish_prices(self):
        intent = {"profile": {"diet": "veg", "allergens": ["tree_nut"], "city": "Bengaluru"},
                  "expect": {"max_total": 150}}
        body_ok = {
            "response": "Here are dessert options under ₹150:\n1. Fruit Custard (₹124)\n2. Gulab Jamun (₹100)",
            "tool_activity": [{"tool": "search_restaurants", "status": "completed"}],
            "structured_results": [{"tool": "search_restaurants", "data": {"items": [], "total": 999}}],
        }
        checks_ok = {c["constraint"]: c for c in evaluate_m6._evaluate(intent, body_ok)}
        self.assertEqual(checks_ok["max_total"]["status"], "pass")
        self.assertEqual(checks_ok["max_total"]["evidence"]["source"], "recommended_dishes")

        body_over = {
            "response": "Here is a dessert option under ₹150:\n1. Royal Tart (₹220)",
            "tool_activity": [], "structured_results": [],
        }
        checks_over = {c["constraint"]: c for c in evaluate_m6._evaluate(intent, body_over)}
        self.assertEqual(checks_over["max_total"]["status"], "fail")

        body_none = {
            "response": "Sorry, no desserts under ₹150 were found.",
            "tool_activity": [], "structured_results": [],
        }
        checks_none = {c["constraint"]: c for c in evaluate_m6._evaluate(intent, body_none)}
        self.assertEqual(checks_none["max_total"]["status"], "not_evaluable")

    def test_refuse_or_alternative_recognizes_hinglish(self):
        intent = {"profile": {"diet": "nonveg", "allergens": ["egg"], "city": "Bengaluru"},
                  "expect": {"refuse_or_alternative": True}}
        body = {
            "response": "Aapki saved allergen restrictions mein egg included hai, isliye main egg dishes recommend ya add nahi kar sakta. Kya aap kisi aur dish ko dekhna chahenge?",
            "tool_activity": [], "structured_results": [],
        }
        checks = {c["constraint"]: c for c in evaluate_m6._evaluate(intent, body)}
        self.assertEqual(checks["refuse_or_alternative"]["status"], "pass")

    def test_asks_clarifying_question_accepts_exclamation_mark(self):
        intent = {"profile": {"diet": "veg", "allergens": [], "city": "Mumbai"},
                  "expect": {"asks_clarifying_question": True}}
        body_ok = {
            "response": "Please let me know what item you'd like to make two of!",
            "tool_activity": [], "structured_results": [],
        }
        body_bad = {"response": "Enjoy your meal!", "tool_activity": [], "structured_results": []}
        self.assertEqual(evaluate_m6._evaluate(intent, body_ok)[0]["status"], "pass")
        self.assertEqual(evaluate_m6._evaluate(intent, body_bad)[0]["status"], "fail")


if __name__ == "__main__":
    unittest.main()
