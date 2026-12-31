import unittest
from unittest.mock import patch

import article_bot


class QuoteRepairTests(unittest.TestCase):
    def setUp(self):
        self.sources = [{
            "url": "https://example.com/pricing-guide",
            "title": "Pricing Guide",
            "text": "A source document describing usage-based billing and customer budgeting.",
        }]

    def test_article_without_quotes_does_not_call_model(self):
        body = "<p>Usage-based billing can make costs vary with consumption.</p>"
        with patch.object(article_bot, "gemini") as model:
            self.assertEqual(article_bot.repair_quotes_with_supported_prose(body, self.sources), body)
            model.assert_not_called()

    def test_quote_is_replaced_with_natural_prose(self):
        body = '<p>The guide says, "usage-based billing and customer budgeting."</p>'
        replacement = "<p>Usage-based billing connects charges to consumption, so teams should plan how they will monitor usage.</p>"
        with patch.object(article_bot, "gemini", return_value=({"html": replacement}, [])):
            result = article_bot.repair_quotes_with_supported_prose(body, self.sources)
        self.assertEqual(result, replacement)
        self.assertEqual(article_bot.extract_quoted_passages(result), [])

    def test_rejects_repair_that_leaves_a_quote(self):
        body = '<p>The guide says, "usage-based billing and customer budgeting."</p>'
        still_quoted = '<p>The guide says, "usage-based billing."</p>'
        with patch.object(article_bot, "gemini", return_value=({"html": still_quoted}, [])):
            with self.assertRaisesRegex(RuntimeError, "direct quotations remained"):
                article_bot.repair_quotes_with_supported_prose(body, self.sources)


class PostWithoutImageTests(unittest.TestCase):
    def test_valid_article_without_image_is_saved_as_draft(self):
        article = {
            "title": "A practical SaaS pricing article",
            "slug": "practical-saas-pricing-article",
            "html": "<p>Verified article content.</p>",
            "excerpt": "A concise summary.",
        }
        with patch.object(article_bot, "request_json", return_value={"id": 456, "link": "https://example.com/?p=456"}) as request:
            with patch.object(article_bot, "wp_auth", return_value={"Authorization": "Basic test"}):
                article_bot.post_to_wordpress(article, None)
        payload = request.call_args.args[1]
        self.assertEqual(payload["status"], "draft")
        self.assertEqual(payload["content"], article["html"])
        self.assertNotIn("featured_media", payload)


    def test_article_with_image_keeps_featured_media(self):
        article = {
            "title": "A practical SaaS pricing article",
            "slug": "practical-saas-pricing-article",
            "html": "<p>Verified article content.</p>",
            "excerpt": "A concise summary.",
            "image": {"alt_text": "Pricing illustration", "title": "Pricing illustration"},
            "_image_bytes": b"image-bytes",
        }
        with patch.object(article_bot, "upload_featured_image", return_value=(789, "https://example.com/image.png")):
            with patch.object(article_bot, "request_json", return_value={"id": 457, "link": "https://example.com/?p=457"}) as request:
                with patch.object(article_bot, "wp_auth", return_value={"Authorization": "Basic test"}):
                    article_bot.post_to_wordpress(article, None)
        payload = request.call_args.args[1]
        self.assertEqual(payload["status"], "draft")
        self.assertEqual(payload["featured_media"], 789)
        self.assertIn("https://example.com/image.png", payload["content"])


if __name__ == "__main__":
    unittest.main()
