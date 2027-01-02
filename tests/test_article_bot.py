import unittest
import os
import tempfile
from unittest.mock import patch

import article_bot


class PersistentDuplicateIndexTests(unittest.TestCase):
    def test_first_run_builds_full_index_and_second_run_uses_modified_after(self):
        with tempfile.TemporaryDirectory() as directory:
            index_path = os.path.join(directory, "wordpress-posts.json")
            published = [{
                "id": 101, "slug": "first-post", "title": {"rendered": "First Post"},
                "excerpt": {"rendered": "Summary"}, "content": {"rendered": "<h2>Angle</h2>"},
                "date_gmt": "2027-01-01T00:00:00", "modified_gmt": "2027-01-01T00:00:00",
                "status": "publish",
            }]
            base_responses = [
                {"id": 7, "capabilities": {"edit_others_posts": True}},
                published, [], [],
            ]
            with patch.dict(os.environ, {"WP_DUPLICATE_INDEX_PATH": index_path}):
                with patch.object(article_bot, "wp_auth", return_value={"Authorization": "Basic test"}):
                    with patch.object(article_bot, "request_json", side_effect=base_responses) as request:
                        titles, _, history = article_bot.existing_posts()
                    self.assertEqual(titles, ["First Post"])
                    self.assertEqual(history[0]["id"], 101)
                    self.assertTrue(os.path.exists(index_path))
                    changed = [{
                        "id": 102, "slug": "second-post", "title": {"rendered": "Second Post"},
                        "excerpt": {"rendered": "New summary"}, "content": {"rendered": "<h2>New angle</h2>"},
                        "date_gmt": "2027-01-02T00:00:00", "modified_gmt": "2027-01-02T00:00:00",
                        "status": "draft",
                    }]
                    with patch.object(article_bot, "request_json", side_effect=[
                        {"id": 7, "capabilities": {"edit_others_posts": True}},
                        [], changed, [],
                    ]) as incremental_request:
                        titles, _, history = article_bot.existing_posts()
                self.assertEqual(set(titles), {"First Post", "Second Post"})
                self.assertEqual({item["id"] for item in history}, {101, 102})
                queried_urls = [call.args[0] for call in incremental_request.call_args_list[1:]]
                self.assertTrue(all("modified_after=" in url for url in queried_urls))


    def test_corrupt_index_falls_back_to_full_wordpress_inventory(self):
        with tempfile.TemporaryDirectory() as directory:
            index_path = os.path.join(directory, "wordpress-posts.json")
            with open(index_path, "w", encoding="utf-8") as handle:
                handle.write("{broken")
            with patch.dict(os.environ, {"WP_DUPLICATE_INDEX_PATH": index_path}):
                with patch.object(article_bot, "wp_auth", return_value={"Authorization": "Basic test"}):
                    with patch.object(article_bot, "request_json", side_effect=[
                        {"id": 7, "capabilities": {"edit_others_posts": True}},
                        [], [], [],
                    ]) as request:
                        article_bot.existing_posts()
            urls = [call.args[0] for call in request.call_args_list[1:]]
            self.assertTrue(all("modified_after=" not in url for url in urls))


class ExistingPostsInventoryTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.env_patch = patch.dict(os.environ, {"WP_DUPLICATE_INDEX_PATH": os.path.join(self.tempdir.name, "index.json")})
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

    def test_requires_visibility_into_other_authors_posts(self):
        with patch.object(article_bot, "wp_auth", return_value={"Authorization": "Basic test"}):
            with patch.object(article_bot, "request_json", return_value={"id": 7, "capabilities": {"edit_others_posts": False}}) as request:
                with self.assertRaisesRegex(RuntimeError, "edit_others_posts"):
                    article_bot.existing_posts()
        self.assertEqual(request.call_count, 1)

    def test_reads_published_drafts_and_scheduled_posts_without_author_filter(self):
        published = [{
            "id": 1, "slug": "published-one", "title": {"rendered": "Published One"},
            "excerpt": {"rendered": "Published summary"}, "content": {"rendered": "<h2>Published angle</h2>"},
            "status": "publish",
        }]
        draft = [{
            "id": 2, "slug": "draft-one", "title": {"rendered": "Draft One"},
            "excerpt": {"rendered": "Draft summary"}, "content": {"rendered": "<h2>Draft angle</h2>"},
            "status": "draft",
        }]
        future = [{
            "id": 3, "slug": "future-one", "title": {"rendered": "Future One"},
            "excerpt": {"rendered": "Future summary"}, "content": {"rendered": "<h2>Future angle</h2>"},
            "date_gmt": "2027-01-03T12:00:00", "status": "future",
        }]
        responses = [
            {"id": 7, "capabilities": {"edit_others_posts": True}},
            published, draft, future,
        ]
        with patch.object(article_bot, "wp_auth", return_value={"Authorization": "Basic test"}):
            with patch.object(article_bot, "request_json", side_effect=responses) as request:
                titles, latest_future, history = article_bot.existing_posts()
        self.assertEqual(titles, ["Published One", "Draft One", "Future One"])
        self.assertEqual([item["status"] for item in history], ["publish", "draft", "future"])
        self.assertEqual(latest_future.isoformat(), "2027-01-03T12:00:00")
        post_urls = [call.args[0] for call in request.call_args_list[1:]]
        self.assertEqual(len(post_urls), 3)
        self.assertTrue(all("status=" in url and "context=edit" in url for url in post_urls))
        self.assertTrue(all("&author=" not in url for url in post_urls))


    def test_inventory_paginates_beyond_ten_pages_until_complete(self):
        pages = [[{
            "id": page * 100 + i + 1, "slug": f"post-{page * 100 + i}",
            "title": {"rendered": f"Post {page * 100 + i}"},
            "excerpt": {"rendered": ""}, "content": {"rendered": ""},
            "status": "publish",
        } for i in range(100)] for page in range(10)]
        final_page = [{
            "id": 1001, "slug": "post-1000", "title": {"rendered": "Post 1000"},
            "excerpt": {"rendered": ""}, "content": {"rendered": ""},
            "status": "publish",
        }]
        responses = [
            {"id": 7, "capabilities": {"edit_others_posts": True}},
            *pages,
            final_page,
            [],
            [],
        ]
        with patch.object(article_bot, "wp_auth", return_value={"Authorization": "Basic test"}):
            with patch.object(article_bot, "request_json", side_effect=responses) as request:
                titles, _, history = article_bot.existing_posts()
        self.assertEqual(len(titles), 1001)
        self.assertEqual(len(history), 1001)
        self.assertIn("page=11", request.call_args_list[11].args[0])
        self.assertEqual(request.call_count, 14)


    def test_repeated_full_page_fails_closed_instead_of_looping(self):
        repeated_page = [{
            "id": i + 1, "slug": f"post-{i}", "title": {"rendered": f"Post {i}"},
            "excerpt": {"rendered": ""}, "content": {"rendered": ""},
            "status": "publish",
        } for i in range(100)]
        with patch.object(article_bot, "wp_auth", return_value={"Authorization": "Basic test"}):
            with patch.object(article_bot, "request_json", side_effect=[
                {"id": 7, "capabilities": {"edit_others_posts": True}},
                repeated_page, repeated_page,
            ]) as request:
                with self.assertRaisesRegex(RuntimeError, "repeated inventory page 2"):
                    article_bot.existing_posts()
        self.assertEqual(request.call_count, 3)


class PracticalReaderActionTests(unittest.TestCase):
    def test_cosine_similarity_detects_reused_outline(self):
        score = article_bot.cosine_topic_similarity(
            "real time telemetry drift billing accuracy invoice reconciliation",
            "reconciling telemetry drift and billing inaccuracies for real time invoices",
        )
        self.assertGreaterEqual(score, 0.55)

    def test_early_topic_gate_rejects_overlapping_title_and_outline(self):
        plan = {"topic":"real time telemetry drift billing accuracy", "title":"Reconciling Telemetry Drift and Billing Inaccuracies", "outline":["Invoice reconciliation", "Usage variance"]}
        history = [{"title":"Real-Time Telemetry Drift and Billing Inaccuracies", "angles":["Invoice reconciliation", "Usage variance"]}]
        self.assertIn("early cosine", article_bot.early_topic_similarity_reason(plan, history))

    def test_vendor_pricing_category_is_distinguished_from_strategy_guide(self):
        self.assertTrue(article_bot.is_vendor_pricing_breakdown({"category":"vendor_pricing_breakdown"}))
        self.assertFalse(article_bot.is_vendor_pricing_breakdown({"category":"strategy_guide", "title":"Usage-Based Pricing Strategy"}))

    def test_tagged_source_backed_illustrative_price_skips_structured_extractor(self):
        body = '<p>For illustration, <span data-price-example="illustrative">$49/month</span> shows the calculation.</p>'
        sources = [{"url":"https://example.com/guide", "text":"An example calculation uses $49/month to illustrate the model."}]
        with patch.object(article_bot, "gemini") as model:
            self.assertEqual(article_bot.validate_article_price_claims(body, sources, {"category":"strategy_guide"}), [])
            model.assert_not_called()

    def test_tagged_illustrative_price_must_exist_in_fetched_source(self):
        body = '<p>For illustration, <span data-price-example="illustrative">$49/month</span> shows the calculation.</p>'
        with self.assertRaisesRegex(RuntimeError, "not present in fetched source"):
            article_bot.validate_article_price_claims(body, [{"url":"https://example.com", "text":"A usage-based pricing guide."}], {"category":"strategy_guide"})

    def test_general_guide_rejects_untagged_dollar_amount(self):
        body = "<p>A sample could cost $49 per month.</p>"
        with self.assertRaisesRegex(RuntimeError, "untagged dollar amounts"):
            article_bot.validate_article_price_claims(body, [{"url":"https://example.com", "text":"A guide."}], {"category":"strategy_guide"})

    def test_editorial_repair_rejects_short_or_truncated_patch(self):
        original = "<p>" + ("useful supported article content " * 300) + "</p>"
        short = "<p>" + ("short content " * 100) + "</p>"
        half = "<p>" + ("useful supported article content " * 120) + "</p>"
        self.assertFalse(article_bot.editorial_repair_is_safe(original, short))
        self.assertFalse(article_bot.editorial_repair_is_safe(original, half))
        self.assertTrue(article_bot.editorial_repair_is_safe(original, original))

    def test_editorial_repair_enforces_seventy_percent_retention_above_word_floor(self):
        original = "<p>" + ("useful supported article content " * 400) + "</p>"
        below_seventy_percent = "<p>" + ("useful supported article content " * 250) + "</p>"
        above_seventy_percent = "<p>" + ("useful supported article content " * 300) + "</p>"
        self.assertFalse(article_bot.editorial_repair_is_safe(original, below_seventy_percent))
        self.assertTrue(article_bot.editorial_repair_is_safe(original, above_seventy_percent))

    def test_unverifiable_price_scrub_removes_whole_price_block_only(self):
        body = "<p>Useful procurement context.</p><p>The Pro plan costs $20 per user monthly.</p><ul><li>Check the user limit and calculate expected seat costs.</li></ul>"
        cleaned, removed = article_bot.remove_price_bearing_blocks(body)
        self.assertEqual(removed, 1)
        self.assertIn("Useful procurement context", cleaned)
        self.assertNotIn("$20", cleaned)
        self.assertIn("Check the user limit", cleaned)

    def test_unwrapped_price_text_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "outside removable"):
            article_bot.remove_price_bearing_blocks("Unwrapped price: $20 per user monthly")

    def test_accepts_four_specific_reader_actions_in_dedicated_section(self):
        body = """
        <h2>What to Check Before You Decide</h2>
        <ul>
          <li>Check the plan's user allowance and calculate the extra monthly cost for additional seats.</li>
          <li>Verify whether the reporting and integration features are included or require an upgrade.</li>
          <li>Compare monthly billing with annual billing and confirm the renewal commitment.</li>
          <li>Inspect the contract renewal term and document the required notice period.</li>
        </ul>
        """
        self.assertEqual(article_bot.validate_practical_reader_actions(body), 4)

    def test_rejects_generic_advice(self):
        body = """
        <h2>What to Check Before You Decide</h2>
        <ul>
          <li>Do your research before making a purchase decision.</li>
          <li>Consider your needs and choose the best product for your business.</li>
          <li>Compare your options and make an informed decision.</li>
          <li>Check the plan's seat allowance and calculate expected seat costs.</li>
        </ul>
        """
        with self.assertRaisesRegex(ValueError, "4–5 specific"):
            article_bot.validate_practical_reader_actions(body)

    def test_rejects_fewer_than_three_specific_actions(self):
        body = """
        <h2>What to Check Before You Decide</h2>
        <ul>
          <li>Check the plan's user allowance and calculate the extra monthly cost for additional seats.</li>
          <li>Verify whether reporting features are included in the selected plan.</li>
        </ul>
        """
        with self.assertRaisesRegex(ValueError, "found 2"):
            article_bot.validate_practical_reader_actions(body)


    def test_repair_replaces_incomplete_checklist_without_creating_second_section(self):
        original = """
        <p>Preserve this useful article explanation about billing operations.</p>
        <h2>What to Check Before You Decide</h2>
        <p>Use these checks to prepare for procurement.</p>
        <ul>
          <li>Check the plan's user allowance and calculate the extra monthly cost for additional seats.</li>
          <li>Verify whether reporting features are included in the selected plan.</li>
        </ul>
        <h2>Implementation Trade-offs</h2>
        <p>Preserve this later section too.</p>
        """
        checklist = """
        <ul>
          <li>Check the plan's user allowance and calculate the extra monthly cost for additional seats.</li>
          <li>Verify whether the reporting and integration features are included or require an upgrade.</li>
          <li>Compare monthly billing with annual billing and confirm the renewal commitment.</li>
          <li>Inspect the contract renewal term and document the required notice period.</li>
        </ul>
        """
        updated = article_bot.merge_practical_checklist(original, checklist)
        self.assertIsNotNone(updated)
        self.assertEqual(len(__import__("re").findall(r"(?i)<h2[^>]*>\s*(?:what to check before you decide|questions to ask)\s*</h2>", updated)), 1)
        self.assertEqual(len(__import__("re").findall(r"(?is)<li\b", article_bot.practical_check_section(updated))), 4)
        self.assertIn("Use these checks to prepare for procurement.", updated)
        self.assertIn("Preserve this later section too.", updated)
        self.assertNotIn("Verify whether reporting features are included in the selected plan.", updated)
        self.assertEqual(article_bot.validate_practical_reader_actions(updated), 4)

    def test_repair_adds_dedicated_checklist_when_missing(self):
        original = "<p>Preserve the original article body and all its useful details.</p>"
        checklist = """
        <ul>
          <li>Check the plan's user allowance and calculate the extra monthly cost for additional seats.</li>
          <li>Verify whether the reporting and integration features are included or require an upgrade.</li>
          <li>Compare monthly billing with annual billing and confirm the renewal commitment.</li>
          <li>Inspect the contract renewal term and document the required notice period.</li>
        </ul>
        """
        updated = article_bot.merge_practical_checklist(original, checklist)
        self.assertIn("Preserve the original article body", updated)
        self.assertEqual(article_bot.validate_practical_reader_actions(updated), 4)

    def test_repair_rejects_four_list_items_when_not_all_are_specific_actions(self):
        checklist = """
        <ul>
          <li>Do your research before making a purchase decision.</li>
          <li>Consider your needs and choose the best product for your business.</li>
          <li>Compare your options and make an informed decision.</li>
          <li>Check the plan's seat allowance and calculate expected seat costs.</li>
        </ul>
        """
        self.assertIsNone(article_bot.merge_practical_checklist("<p>Article body.</p>", checklist))


class TopicDuplicateTests(unittest.TestCase):
    def test_record_topic_decision_persists_rejected_concept_immediately(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger_path = os.path.join(directory, "topic-ledger.json")
            with patch.dict(os.environ, {"TOPIC_LEDGER_PATH": ledger_path}):
                records = []
                plan = {
                    "topic": "auditing metered event reconciliation",
                    "title": "Auditing Metered Event Reconciliation",
                    "reader_problem": "Operators cannot trace event mismatches",
                    "angle": "Reconciliation controls",
                    "outline": ["Event identity", "Replay handling", "Audit evidence", "Exception ownership"],
                }
                article_bot.record_topic_ledger(records, plan, "rejected", "near-duplicate")
                with open(ledger_path, encoding="utf-8") as handle:
                    saved = __import__("json").load(handle)
            self.assertEqual(len(saved["records"]), 1)
            self.assertEqual(saved["records"][0]["status"], "rejected")
            self.assertEqual(saved["records"][0]["title"], plan["title"])


    def test_semantic_topic_review_rejects_same_problem_with_different_wording(self):
        candidate = {
            "title": "Forecasting Platform Subscription Exposure",
            "topic": "forecasting SaaS platform contract costs",
            "reader_problem": "Finance teams cannot predict annual platform spend",
            "angle": "Budget forecasting",
            "outline": ["Map contracts", "Forecast renewals", "Model spend"],
        }
        history = [{
            "title": "Planning for SaaS Renewal Cost Volatility",
            "topic": "predicting software renewal expenditure",
            "reader_problem": "Finance leaders struggle to forecast annual software spend",
            "angle": "Budget planning",
            "angles": ["Map renewals", "Forecast total cost"],
        }]
        response = {
            "reviews": [{
                "candidate_index": 0,
                "duplicate": True,
                "matching_existing_title": "Planning for SaaS Renewal Cost Volatility",
                "reason": "Both address forecasting annual software contract spend.",
            }]
        }
        with patch.object(article_bot, "gemini", return_value=(response, [])):
            reviews = article_bot.semantic_topic_review([candidate], history)
        self.assertTrue(reviews[0]["duplicate"])

    def test_semantic_topic_review_fails_closed_when_candidate_missing(self):
        candidate = {"title": "Example", "topic": "example", "outline": ["A"]}
        with patch.object(article_bot, "gemini", return_value=({"reviews": []}, [])):
            with self.assertRaisesRegex(RuntimeError, "did not assess every candidate"):
                article_bot.semantic_topic_review([candidate], [{"title": "Old"}])

    def test_final_check_excludes_only_current_reserved_plan(self):
        selected = {"title": "Selected Topic", "topic": "selected concept"}
        ledger = [
            {"title": "Selected Topic", "topic": "selected concept", "status": "reserved"},
            {"title": "Earlier Rejected Idea", "topic": "unrelated earlier concept", "status": "rejected"},
        ]
        remaining = article_bot.topic_ledger_without_selected_plan(ledger, selected)
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["title"], "Earlier Rejected Idea")

    def test_topic_ledger_does_not_truncate_long_history(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "topic-ledger.json")
            records = [{"title": f"Independent concept {index}", "topic": f"concept {index}", "status": "rejected"} for index in range(5100)]
            article_bot.save_topic_ledger(records, path)
            self.assertEqual(len(article_bot.load_topic_ledger(path)), 5100)

    def test_candidate_pool_rejects_old_concept_then_selects_distinct_idea(self):
        duplicate = {
            "topic": "tenant metering accuracy and billing reconciliation",
            "title": "A Guide to Tenant Metering Accuracy",
            "category": "engineering_guide",
            "reader_problem": "Operators need to reconcile tenant usage events with invoices",
            "angle": "Metering audit and reconciliation",
            "outline": ["Capture usage events", "Reconcile invoices", "Find missing events", "Audit corrections"],
        }
        distinct = {
            "topic": "international tax treatment for SaaS reseller contracts",
            "title": "Managing Tax Responsibilities in SaaS Reseller Agreements",
            "category": "buyer_operations_guide",
            "reader_problem": "Channel teams need to identify tax responsibilities in reseller contracts",
            "angle": "Contract allocation of tax obligations",
            "outline": ["Map transaction roles", "Review contract clauses", "Check jurisdiction coverage", "Document responsibilities"],
        }
        history = [{
            "title": "Auditing Multi-Tenant Usage Metering",
            "topic": duplicate["topic"],
            "reader_problem": duplicate["reader_problem"],
            "angle": duplicate["angle"],
            "angles": duplicate["outline"],
        }]
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "topic-ledger.json")
            with patch.dict(os.environ, {"TOPIC_LEDGER_PATH": path}):
                with patch.object(
                    article_bot,
                    "gemini",
                    side_effect=[
                        ({"candidates": [duplicate, distinct]}, []),
                        ({"reviews": [{
                            "candidate_index": 0,
                            "duplicate": False,
                            "matching_existing_title": "",
                            "reason": "Different reader problem and independent purpose.",
                        }]}, []),
                    ],
                ):
                    selected = article_bot.choose_independent_topic(history, [])
                self.assertEqual(selected["title"], distinct["title"])
                ledger = article_bot.load_topic_ledger(path)
                self.assertEqual([item["status"] for item in ledger], ["rejected", "reserved"])
                self.assertIn("cosine topic similarity", ledger[0]["reason"])

    def test_topic_ledger_persists_rejected_and_reserved_ideas(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "topic-ledger.json")
            records = []
            plan = {
                "topic": "metering accuracy in multi-tenant platforms",
                "title": "Auditing Multi-Tenant Usage Metering",
                "reader_problem": "Operators need to detect tenant-level metering drift",
                "angle": "Operational audit controls",
                "outline": ["Event capture", "Reconciliation", "Audit trails", "Exception handling"],
            }
            article_bot.record_topic_ledger(records, plan, "rejected", "overlaps existing concept")
            article_bot.save_topic_ledger(records, path)
            loaded = article_bot.load_topic_ledger(path)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0]["status"], "rejected")
            self.assertIn("overlaps existing concept", loaded[0]["reason"])
            self.assertIsNotNone(article_bot.early_topic_similarity_reason(plan, loaded))

    def test_early_topic_gate_checks_reader_problem_and_angle(self):
        plan = {
            "topic": "tenant metering audit controls",
            "title": "A New Guide to Platform Billing Operations",
            "reader_problem": "Operators need to detect tenant-level metering drift",
            "angle": "Operational audit controls",
            "outline": ["Event capture", "Reconciliation", "Audit trails", "Exception handling"],
        }
        history = [{
            "title": "Auditing Multi-Tenant Usage Metering",
            "reader_problem": "Operators need to detect tenant-level metering drift",
            "angle": "Operational audit controls",
            "angles": ["Event capture", "Reconciliation", "Audit trails", "Exception handling"],
        }]
        self.assertIsNotNone(article_bot.early_topic_similarity_reason(plan, history))

    def test_rejects_same_topic_with_reworded_title(self):
        article = {
            "topic": "usage based pricing overage controls",
            "title": "How to Control Unexpected Usage Based Pricing Overages",
            "slug": "control-usage-overages",
            "excerpt": "A practical guide to monitoring usage and controlling unexpected overage charges.",
            "html": "<h2>Monitor usage</h2><h2>Set overage limits</h2>",
        }
        history = [{
            "title": "Managing Usage-Based Billing and Overage Costs",
            "slug": "managing-usage-billing",
            "excerpt": "Monitor consumption and configure controls to prevent unexpected overage costs.",
            "angles": ["Usage alerts", "Overage limits"],
        }]
        reason = article_bot.duplicate_topic_reason(article, history)
        self.assertIsNotNone(reason)
        self.assertIn("near-duplicate", reason)

    def test_rejects_reused_title_name_ignoring_case_punctuation_and_spacing(self):
        article = {
            "title": "The SaaS Billing Trap: Usage-Based Pricing!",
            "slug": "new-slug",
            "html": "<h2>Different sections</h2>",
        }
        history = [{
            "title": "the saas billing trap usage based pricing",
            "slug": "old-slug",
            "excerpt": "A different excerpt.",
            "angles": [],
        }]
        reason = article_bot.duplicate_topic_reason(article, history)
        self.assertIsNotNone(reason)
        self.assertIn("duplicate article name/title", reason)

    def test_allows_distinct_adjacent_topic(self):
        article = {
            "topic": "annual contract renewal negotiation",
            "title": "A SaaS Buyer Checklist for Annual Renewal Negotiations",
            "slug": "annual-renewal-negotiations",
            "excerpt": "Prepare for a renewal discussion with a vendor.",
            "html": "<h2>Prepare</h2><h2>Review terms</h2>",
        }
        history = [{
            "title": "How to Control Unexpected Usage Based Pricing Overages",
            "slug": "control-usage-overages",
            "excerpt": "A practical guide to monitoring usage and controlling overage charges.",
            "angles": ["Usage alerts", "Overage limits"],
        }]
        self.assertIsNone(article_bot.duplicate_topic_reason(article, history))


class StructuredPriceConflictTests(unittest.TestCase):
    def claim(self, amount, source, **overrides):
        claim = {
            "product": "Acme CRM",
            "plan": "Pro",
            "billing_period": "monthly",
            "seat_type": "per user",
            "pricing_basis": "subscription",
            "kind": "fixed",
            "amounts": [amount],
            "source_url": source,
        }
        claim.update(overrides)
        return claim


    def evidence_claim(self, amount, source, evidence=None, **overrides):
        claim = self.claim(amount, source, **overrides)
        claim["included_offering"] = overrides.get("included_offering", "contact management, deal tracking, and reporting")
        claim["evidence_text"] = evidence or (
            f"Acme CRM Pro costs {amount} per user monthly on a subscription basis, including contact management, deal tracking, and reporting."
        )
        return claim

    def test_article_price_sentence_requires_structured_source_support(self):
        sentence = "Acme CRM Pro costs $20 per user monthly on a subscription basis, including contact management, deal tracking, and reporting."
        sources = [{"url":"https://a.example/pricing","text":sentence}]
        claim = self.evidence_claim("$20", "https://a.example/pricing", evidence=sentence)
        claim["article_sentence"] = sentence
        with patch.object(article_bot, "gemini", return_value=({"claims":[claim]}, [])):
            self.assertEqual(article_bot.validate_article_price_claims(f"<p>{sentence}</p>", sources), [sentence])

    def test_rejects_generic_access_only_price_description(self):
        sentence = "Acme CRM Pro costs $20 per user monthly on a subscription basis, including access to the platform."
        sources = [{"url":"https://a.example/pricing","text":sentence}]
        claim = self.evidence_claim(
            "$20", "https://a.example/pricing", evidence=sentence,
            included_offering="access to the platform",
        )
        with self.assertRaisesRegex(ValueError, "specific product, plan"):
            article_bot.validate_price_claim_evidence([claim], sources)

    def test_article_price_requires_included_offering_in_same_paragraph(self):
        evidence = "Acme CRM Pro costs $20 per user monthly on a subscription basis, including contact management, deal tracking, and reporting."
        sentence = "Acme CRM Pro costs $20 per user monthly on a subscription basis."
        sources = [{"url":"https://a.example/pricing","text":evidence}]
        claim = self.evidence_claim("$20", "https://a.example/pricing", evidence=evidence)
        claim["article_sentence"] = sentence
        body = f"<p>{sentence}</p><p>The plan includes contact management, deal tracking, and reporting.</p>"
        with patch.object(article_bot, "gemini", return_value=({"claims":[claim]}, [])):
            with self.assertRaisesRegex(ValueError, "same paragraph"):
                article_bot.validate_article_price_claims(body, sources)

    def test_article_price_uses_two_source_majority_and_discards_outlier(self):
        sentence = "Acme CRM Pro costs $20 per user monthly on a subscription basis, including contact management, deal tracking, and reporting."
        outlier_sentence = "Acme CRM Pro costs $25 per user monthly on a subscription basis, including contact management, deal tracking, and reporting."
        sources = [
            {"url":"https://a.example/pricing","text":sentence},
            {"url":"https://b.example/pricing","text":sentence},
            {"url":"https://c.example/pricing","text":outlier_sentence},
        ]
        claims = []
        for url in ("https://a.example/pricing", "https://b.example/pricing"):
            claim = self.evidence_claim("$20", url, evidence=sentence)
            claim["article_sentence"] = sentence
            claims.append(claim)
        outlier = self.evidence_claim("$25", "https://c.example/pricing", evidence=outlier_sentence)
        outlier["article_sentence"] = ""
        claims.append(outlier)
        with patch.object(article_bot, "gemini", return_value=({"claims":claims}, [])):
            self.assertEqual(article_bot.validate_article_price_claims(f"<p>{sentence}</p>", sources), [sentence])

    def test_article_price_cannot_use_discarded_outlier(self):
        sentence = "Acme CRM Pro costs $25 per user monthly on a subscription basis, including contact management, deal tracking, and reporting."
        majority = "Acme CRM Pro costs $20 per user monthly on a subscription basis, including contact management, deal tracking, and reporting."
        sources = [
            {"url":"https://a.example/pricing","text":majority},
            {"url":"https://b.example/pricing","text":majority},
            {"url":"https://c.example/pricing","text":sentence},
        ]
        claims = []
        for url in ("https://a.example/pricing", "https://b.example/pricing"):
            claim = self.evidence_claim("$20", url, evidence=majority)
            claim["article_sentence"] = ""
            claims.append(claim)
        outlier = self.evidence_claim("$25", "https://c.example/pricing", evidence=sentence)
        outlier["article_sentence"] = sentence
        claims.append(outlier)
        with patch.object(article_bot, "gemini", return_value=({"claims":claims}, [])):
            with self.assertRaisesRegex(RuntimeError, "outlier"):
                article_bot.validate_article_price_claims(f"<p>{sentence}</p>", sources)

    def test_article_starting_price_and_range_are_not_conflicts(self):
        starting = "Acme CRM Pro starts at $20 per user monthly on a subscription basis, including contact management, deal tracking, and reporting."
        range_sentence = "Acme CRM Pro costs $20 to $50 per user monthly on a subscription basis, including contact management, deal tracking, and reporting."
        sources = [
            {"url":"https://a.example/pricing","text":starting},
            {"url":"https://b.example/pricing","text":range_sentence},
        ]
        first = self.evidence_claim(
            "$20", "https://a.example/pricing", evidence=starting,
            kind="starting"
        )
        first["article_sentence"] = starting
        second = self.evidence_claim(
            None, "https://b.example/pricing", evidence=range_sentence,
            kind="range", amounts=["$20", "$50"]
        )
        second["article_sentence"] = range_sentence
        body = f"<p>{starting}</p><p>{range_sentence}</p>"
        with patch.object(article_bot, "gemini", return_value=({"claims":[first,second]}, [])):
            self.assertEqual(
                article_bot.validate_article_price_claims(body, sources),
                [starting, range_sentence],
            )

    def test_article_price_sentence_without_extracted_claim_is_rejected(self):
        sentence = "Acme CRM Pro costs $20 per user monthly on a subscription basis, including contact management, deal tracking, and reporting."
        sources = [{"url":"https://a.example/pricing","text":sentence}]
        with patch.object(article_bot, "gemini", return_value=({"claims":[]}, [])):
            with self.assertRaisesRegex(RuntimeError, "no source-verified"):
                article_bot.validate_article_price_claims(f"<p>{sentence}</p>", sources)

    def test_article_price_sentence_cannot_omit_context(self):
        sentence = "Acme CRM Pro costs $20 per user monthly on a subscription basis, including contact management, deal tracking, and reporting."
        article_sentence = "The Pro plan costs $20."
        sources = [{"url":"https://a.example/pricing","text":sentence}]
        claim = self.evidence_claim("$20", "https://a.example/pricing", evidence=sentence)
        claim["article_sentence"] = article_sentence
        with patch.object(article_bot, "gemini", return_value=({"claims":[claim]}, [])):
            with self.assertRaisesRegex(ValueError, "pricing context"):
                article_bot.validate_article_price_claims(f"<p>{article_sentence}</p>", sources)

    def test_article_price_sentence_rejects_unresolved_source_disagreement(self):
        sentence_a = "Acme CRM Pro costs $20 per user monthly on a subscription basis, including contact management, deal tracking, and reporting."
        sentence_b = "Acme CRM Pro costs $25 per user monthly on a subscription basis, including contact management, deal tracking, and reporting."
        sources = [
            {"url":"https://a.example/pricing","text":sentence_a},
            {"url":"https://b.example/pricing","text":sentence_b},
        ]
        first = self.evidence_claim("$20", "https://a.example/pricing", evidence=sentence_a)
        first["article_sentence"] = sentence_a
        second = self.evidence_claim("$25", "https://b.example/pricing", evidence=sentence_b)
        second["article_sentence"] = ""
        with patch.object(article_bot, "gemini", return_value=({"claims":[first,second]}, [])):
            with self.assertRaisesRegex(RuntimeError, "unresolved"):
                article_bot.validate_article_price_claims(f"<p>{sentence_a}</p>", sources)

    def test_verified_claim_requires_exact_passage_from_its_own_source(self):
        sources = [
            {"url": "https://a.example/pricing", "text":
             "Acme CRM Pro costs $20 per user monthly on a subscription basis, including contact management, deal tracking, and reporting."}
        ]
        claim = self.evidence_claim("$20", "https://a.example/pricing")
        result = article_bot.resolve_verified_price_conflicts([claim], sources)
        self.assertEqual(len(result["accepted"]), 1)

    def test_rejects_price_amount_not_in_source_passage(self):
        sources = [
            {"url": "https://a.example/pricing", "text":
             "Acme CRM Pro costs $20 per user monthly on a subscription basis, including contact management, deal tracking, and reporting."}
        ]
        claim = self.evidence_claim("$25", "https://a.example/pricing", evidence="Acme CRM Pro costs $20 per user monthly on a subscription basis, including contact management, deal tracking, and reporting.")
        with self.assertRaisesRegex(ValueError, "not present"):
            article_bot.resolve_verified_price_conflicts([claim], sources)

    def test_rejects_context_stitched_from_another_source(self):
        sources = [
            {"url": "https://a.example/pricing", "text": "Acme CRM Pro costs $20."},
            {"url": "https://b.example/pricing", "text":
             "The $20 price is per user monthly on a subscription basis, including contact management, deal tracking, and reporting."},
        ]
        claim = self.evidence_claim(
            "$20", "https://a.example/pricing",
            evidence="Acme CRM Pro costs $20 per user monthly on a subscription basis, including contact management, deal tracking, and reporting."
        )
        with self.assertRaisesRegex(ValueError, "contiguous passage"):
            article_bot.resolve_verified_price_conflicts([claim], sources)

    def test_rejects_context_not_present_in_source_passage(self):
        sources = [
            {"url": "https://a.example/pricing", "text":
             "Acme CRM Pro costs $20 monthly."}
        ]
        claim = self.evidence_claim("$20", "https://a.example/pricing", evidence="Acme CRM Pro costs $20 monthly.")
        with self.assertRaisesRegex(ValueError, "context"):
            article_bot.resolve_verified_price_conflicts([claim], sources)

    def test_two_matching_sources_discard_one_outlier(self):
        claims = [
            self.claim("$20", "https://a.example/pricing"),
            self.claim("$20", "https://b.example/pricing"),
            self.claim("$25", "https://c.example/pricing"),
        ]
        result = article_bot.resolve_price_conflicts(claims)
        self.assertEqual(len(result["accepted"]), 2)
        self.assertEqual([c["amounts"][0] for c in result["outliers"]], ["$25"])
        self.assertEqual(result["conflicts"], [])

    def test_one_source_cannot_vote_for_two_conflicting_prices(self):
        claims = [
            self.claim("$20", "https://a.example/pricing"),
            self.claim("$25", "https://a.example/pricing"),
            self.claim("$20", "https://b.example/pricing"),
        ]
        result = article_bot.resolve_price_conflicts(claims)
        self.assertEqual(result["accepted"], [])
        self.assertEqual(len(result["conflicts"]), 2)

    def test_same_context_unresolved_disagreement_is_conflict(self):
        claims = [
            self.claim("$20", "https://a.example/pricing"),
            self.claim("$25", "https://b.example/pricing"),
        ]
        result = article_bot.resolve_price_conflicts(claims)
        self.assertEqual(result["accepted"], [])
        self.assertEqual(len(result["conflicts"]), 2)

    def test_different_plan_is_not_compared(self):
        claims = [
            self.claim("$20", "https://a.example/pricing"),
            self.claim("$25", "https://b.example/pricing", plan="Enterprise"),
        ]
        result = article_bot.resolve_price_conflicts(claims)
        self.assertEqual(len(result["accepted"]), 2)
        self.assertEqual(result["conflicts"], [])

    def test_different_billing_period_is_not_compared(self):
        claims = [
            self.claim("$20", "https://a.example/pricing"),
            self.claim("$200", "https://b.example/pricing", billing_period="annual"),
        ]
        result = article_bot.resolve_price_conflicts(claims)
        self.assertEqual(len(result["accepted"]), 2)
        self.assertEqual(result["conflicts"], [])

    def test_range_and_starting_price_alone_are_not_conflict(self):
        claims = [
            self.claim("$20", "https://a.example/pricing", kind="starting"),
            self.claim(
                None, "https://b.example/pricing",
                kind="range", amounts=["$20", "$50"],
            ),
        ]
        result = article_bot.resolve_price_conflicts(claims)
        self.assertEqual(len(result["accepted"]), 2)
        self.assertEqual(result["conflicts"], [])

    def test_starting_and_range_do_not_hide_a_fixed_price_conflict(self):
        claims = [
            self.claim("$20", "https://a.example/pricing", kind="starting"),
            self.claim(None, "https://b.example/pricing", kind="range", amounts=["$20", "$50"]),
            self.claim("$30", "https://c.example/pricing"),
            self.claim("$35", "https://d.example/pricing"),
        ]
        result = article_bot.resolve_price_conflicts(claims)
        self.assertEqual(len(result["accepted"]), 2)
        self.assertEqual(len(result["conflicts"]), 2)

    def test_pricing_context_whitespace_is_normalized(self):
        first = self.claim("$20", "https://a.example/pricing", product="Acme   CRM")
        second = self.claim("$20", "https://b.example/pricing", product=" acme\tCRM ")
        result = article_bot.resolve_price_conflicts([first, second])
        self.assertEqual(len(result["accepted"]), 2)
        self.assertEqual(result["conflicts"], [])

    def test_missing_pricing_context_is_rejected(self):
        claim = self.claim("$20", "https://a.example/pricing")
        del claim["seat_type"]
        with self.assertRaisesRegex(ValueError, "seat_type"):
            article_bot.resolve_price_conflicts([claim])

    def test_duplicate_source_does_not_count_as_independent_support(self):
        claims = [
            self.claim("$20", "https://a.example/pricing"),
            self.claim("$20", "https://a.example/pricing"),
            self.claim("$25", "https://b.example/pricing"),
        ]
        result = article_bot.resolve_price_conflicts(claims)
        self.assertEqual(result["accepted"], [])
        self.assertEqual(len(result["conflicts"]), 2)


class ZeroQuotationPolicyTests(unittest.TestCase):
    def test_allows_contractions_and_possessives(self):
        self.assertFalse(article_bot.contains_quotation_markup("<p>It's a buyer's decision.</p>"))

    def test_rejects_double_quoted_source_wording(self):
        self.assertTrue(article_bot.contains_quotation_markup('<p>The guide says, "usage-based billing".</p>'))

    def test_rejects_curly_and_single_quoted_wording(self):
        self.assertTrue(article_bot.contains_quotation_markup("<p>It describes ‘usage-based billing’ as a model.</p>"))
        self.assertTrue(article_bot.contains_quotation_markup("<p>It describes 'usage-based billing' as a model.</p>"))

    def test_rejects_blockquotes_without_quote_marks(self):
        self.assertTrue(article_bot.contains_quotation_markup("<blockquote><p>Source wording.</p></blockquote>"))

    def test_ignores_html_attribute_quotes(self):
        self.assertFalse(article_bot.contains_quotation_markup('<p><a href="https://example.com">Source page</a></p>'))

    def test_deterministic_guard_rejects_quotes(self):
        with self.assertRaisesRegex(RuntimeError, "Zero-quotation policy"):
            article_bot.assert_no_quotations('<p>The guide says, "usage-based billing".</p>', "test stage")

    def test_deterministic_guard_accepts_clean_natural_prose(self):
        body = "<p>Usage-based billing connects charges to consumption.</p>"
        self.assertIsNone(article_bot.assert_no_quotations(body, "test stage"))


class PostWithoutImageTests(unittest.TestCase):
    def test_wordpress_boundary_rejects_quoted_content_before_network_write(self):
        article = {
            "title": "A practical SaaS pricing article",
            "slug": "practical-saas-pricing-article",
            "html": '<p>The source calls this "usage-based billing".</p>',
            "excerpt": "A concise summary.",
        }
        with patch.object(article_bot, "request_json") as request:
            with self.assertRaisesRegex(RuntimeError, "WordPress content boundary"):
                article_bot.post_to_wordpress(article, None)
            request.assert_not_called()

    def test_valid_article_without_image_is_saved_as_draft(self):
        article = {
            "title": "A practical SaaS pricing article",
            "slug": "practical-saas-pricing-article",
            "html": "<p>Verified article content.</p>",
            "excerpt": "A concise summary.",
        }
        with patch.object(article_bot, "existing_posts", return_value=([], None, [])):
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
            with patch.object(article_bot, "existing_posts", return_value=([], None, [])):
                with patch.object(article_bot, "request_json", return_value={"id": 457, "link": "https://example.com/?p=457"}) as request:
                    with patch.object(article_bot, "wp_auth", return_value={"Authorization": "Basic test"}):
                        article_bot.post_to_wordpress(article, None)
        payload = request.call_args.args[1]
        self.assertEqual(payload["status"], "draft")
        self.assertEqual(payload["featured_media"], 789)
        self.assertIn("https://example.com/image.png", payload["content"])



class GeminiJsonParsingTests(unittest.TestCase):
    def test_parses_json_surrounded_by_prose(self):
        self.assertEqual(
            article_bot.parse_model_json('Here is the result:\n{"title":"Example","html":"<p>Complete</p>"}\nDone.'),
            {"title": "Example", "html": "<p>Complete</p>"},
        )

    def test_parses_json_array(self):
        self.assertEqual(article_bot.parse_model_json("Result: [1, 2, 3]"), [1, 2, 3])

    def test_rejects_truncated_json(self):
        with self.assertRaisesRegex(RuntimeError, "malformed or truncated"):
            article_bot.parse_model_json('{"title":"Example","html":"<p>unfinished')

    def test_rejects_multiple_json_values(self):
        with self.assertRaisesRegex(RuntimeError, "more than one JSON"):
            article_bot.parse_model_json('{"ok":true} {"also":true}')

    def test_gemini_retries_once_after_malformed_json(self):
        malformed = {
            "candidates": [{
                "finishReason": "STOP",
                "content": {"parts": [{"text": '{"title":"unfinished'}]},
            }]
        }
        valid = {
            "candidates": [{
                "finishReason": "STOP",
                "content": {"parts": [{"text": '{"title":"complete"}'}]},
                "groundingMetadata": {"groundingChunks": []},
            }]
        }
        with patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}):
            with patch.object(article_bot, "request_json", side_effect=[malformed, valid]) as request:
                parsed, grounded = article_bot.gemini("test prompt")
        self.assertEqual(parsed, {"title": "complete"})
        self.assertEqual(grounded, [])
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[0].args[1], request.call_args_list[1].args[1])

    def test_gemini_stops_after_one_failed_json_retry(self):
        malformed = {
            "candidates": [{
                "finishReason": "STOP",
                "content": {"parts": [{"text": '{"title":"unfinished'}]},
            }]
        }
        with patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}):
            with patch.object(article_bot, "request_json", side_effect=[malformed, malformed]) as request:
                with self.assertRaisesRegex(RuntimeError, "malformed or truncated"):
                    article_bot.gemini("test prompt")
        self.assertEqual(request.call_count, 2)

    def test_gemini_rejects_max_tokens_even_if_partial_json_parses(self):
        response = {
            "candidates": [{
                "finishReason": "MAX_TOKENS",
                "content": {"parts": [{"text": '{"title":"partial"}'}]},
            }]
        }
        with patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}):
            with patch.object(article_bot, "request_json", return_value=response):
                with self.assertRaisesRegex(RuntimeError, "truncated"):
                    article_bot.gemini("test prompt")



class ArticleHistoryContextRegressionTests(unittest.TestCase):
    def test_build_article_constructs_writer_history_context_before_writer_call(self):
        plan = {
            "title": "A genuinely new topic",
            "topic": "A genuinely new operational problem",
            "category": "strategy_guide",
            "reader_problem": "A distinct buyer decision",
            "angle": "A separate analysis",
            "outline": ["First section", "Second section", "Third section", "Fourth section"],
        }
        prior = {"title": "Existing article", "topic": "Existing topic", "angles": ["Existing angle"]}
        reserved = {
            "title": plan["title"], "topic": plan["topic"],
            "reader_problem": plan["reader_problem"], "angle": plan["angle"],
            "outline": plan["outline"], "status": "reserved",
        }
        with patch.object(article_bot, "load_topic_ledger", return_value=[prior, reserved]):
            with patch.object(article_bot, "choose_independent_topic", return_value=plan):
                with patch.object(article_bot, "gemini", side_effect=RuntimeError("writer reached")) as writer:
                    with self.assertRaisesRegex(RuntimeError, "writer reached"):
                        article_bot.build_article(["Existing article"], [prior])
        prompt = writer.call_args.args[0]
        self.assertIn("Existing article", prompt)
        history_section = prompt.split("ARTICLE HISTORY", 1)[1].split("Also avoid these existing article titles", 1)[0]
        self.assertNotIn("A genuinely new operational problem", history_section)
        self.assertIn("Existing topic", history_section)



class TopicPoolRefreshTests(unittest.TestCase):
    def test_next_pool_prompt_includes_concepts_rejected_from_previous_pool(self):
        rejected = {
            "title": "Previously rejected concept",
            "topic": "A concept that failed category validation",
            "category": "not_allowed",
            "reader_problem": "An unrelated reader problem",
            "angle": "An unrelated angle",
            "outline": ["One", "Two", "Three", "Four"],
        }
        selected = {
            "title": "A fresh independent concept",
            "topic": "A distinct operational decision",
            "category": "strategy_guide",
            "reader_problem": "A separate reader problem",
            "angle": "A different angle",
            "outline": ["One", "Two", "Three", "Four"],
        }
        with patch.object(article_bot, "save_topic_ledger"):
            with patch.object(
                article_bot, "gemini",
                side_effect=[
                    ({"candidates": [rejected]}, []),
                    ({"candidates": [selected]}, []),
                ],
            ) as model:
                with patch.object(
                    article_bot, "semantic_topic_review",
                    return_value={0: {"duplicate": False}},
                ):
                    result = article_bot.choose_independent_topic([], [])
        self.assertEqual(result["title"], "A fresh independent concept")
        second_prompt = model.call_args_list[1].args[0]
        self.assertIn("Previously rejected concept", second_prompt)
        self.assertIn("A concept that failed category validation", second_prompt)


class TopicDiscoveryIndexTests(unittest.TestCase):
    def test_index_includes_distinctive_terms_from_older_history(self):
        history = [
            {
                "title": "Legacy municipal permitting workflow",
                "topic": "Permit review queues and inspection handoffs",
                "reader_problem": "Cities lose visibility across inspection stages",
                "angle": "Track interdepartmental review bottlenecks",
            },
            {
                "title": "Recent CRM seat pricing",
                "topic": "CRM seat allocation",
                "reader_problem": "Unused seats inflate software spend",
                "angle": "Audit assigned licenses",
            },
        ]
        index = article_bot.topic_discovery_index(history)
        self.assertIn("municipal", index)
        self.assertIn("permitting", index)
        self.assertIn("inspection", index)
        self.assertIn("crm", index)

    def test_index_is_bounded_for_large_history(self):
        history = [
            {
                "title": f"Specialized system topic {i}",
                "topic": f"Distinct operational challenge {i}",
                "reader_problem": f"Unique workflow problem {i}",
                "angle": f"Independent analysis {i}",
            }
            for i in range(5000)
        ]
        index = article_bot.topic_discovery_index(history, max_chars=1800)
        self.assertLessEqual(sum(len(term) + 2 for term in index), 1800)
        self.assertTrue(index)


if __name__ == "__main__":
    unittest.main()
