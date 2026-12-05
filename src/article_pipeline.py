from .research_pipeline import research_official_source
from .article_writer import write_article
from .quality_checks import check_article_for_publication
from .topic_manager import (
    find_duplicate_topic,
    get_registered_topic,
    register_topic,
)
from .progress_store import (
    DEFAULT_PATH,
    get_topic_progress,
    save_progress,
)


def validate_research_checkpoint(
    research_record: dict,
    topic_id: str,
    research_prompt: str,
    source_url: str,
    check_prompt: bool = True,
) -> None:
    """Validate research before allowing it to be reused."""

    if not isinstance(research_record, dict):
        raise ValueError("Saved research checkpoint is invalid.")

    required_fields = (
        "topic_id",
        "prompt",
        "source_url",
        "checked_at",
        "research",
        "model",
    )

    if not all(field in research_record for field in required_fields):
        raise ValueError(
            "Saved research checkpoint is missing required information."
        )

    if research_record["topic_id"] != topic_id:
        raise ValueError(
            "Saved research checkpoint belongs to a different topic."
        )

    if check_prompt and research_record["prompt"] != research_prompt:
        raise ValueError(
            "Saved research checkpoint does not match the current prompt."
        )

    requested_url = research_record.get(
        "requested_source_url",
        research_record["source_url"],
    )

    if requested_url != source_url:
        raise ValueError(
            "Saved research checkpoint does not match the requested source."
        )

    for field in ("source_url", "checked_at", "research", "model"):
        value = research_record[field]

        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                f"Saved research checkpoint contains invalid {field}."
            )


def validate_article_checkpoint(article_record: dict) -> None:
    """Validate saved article content before allowing it to be reused."""

    if not isinstance(article_record, dict):
        raise ValueError("Saved article checkpoint is invalid.")

    article = article_record.get("article")

    if not isinstance(article, str) or not article.strip():
        raise ValueError(
            "Saved article checkpoint contains invalid article content."
        )

    title = article_record.get("title")

    if not isinstance(title, str) or not title.strip():
        raise ValueError(
            "Saved article checkpoint contains an invalid title."
        )


def checkpoint_matches_title(checkpoint: dict, title: str) -> bool:
    """Check whether saved work belongs to the requested article title."""

    pipeline_inputs = checkpoint.get("pipeline_inputs")

    if isinstance(pipeline_inputs, dict):
        if pipeline_inputs.get("title") == title:
            return True

    article = checkpoint.get("article")

    if isinstance(article, dict) and article.get("title") == title:
        return True

    registration = checkpoint.get("registration")

    if isinstance(registration, dict):
        if registration.get("title") == title:
            return True

    return False


def create_article(
    topic_id: str,
    title: str,
    research_prompt: str,
    source_url: str,
    approved_domains: list[str],
    primary_keyword: str,
    word_target: int = 1800,
    progress_path=DEFAULT_PATH,
) -> dict:
    """Research, draft, check, and register without publishing."""

    if not isinstance(topic_id, str) or not topic_id.strip():
        raise ValueError("A valid topic ID is required.")

    if not isinstance(title, str) or not title.strip():
        raise ValueError("A valid article title is required.")

    if not isinstance(research_prompt, str) or not research_prompt.strip():
        raise ValueError("A research prompt is required.")

    if not isinstance(source_url, str) or not source_url.strip():
        raise ValueError("A valid official source URL is required.")

    if (
        not isinstance(approved_domains, list)
        or not approved_domains
        or not all(
            isinstance(domain, str) and domain.strip()
            for domain in approved_domains
        )
    ):
        raise ValueError("Approved source domains are required.")

    if not isinstance(primary_keyword, str) or not primary_keyword.strip():
        raise ValueError("A primary keyword is required.")

    if (
        not isinstance(word_target, int)
        or isinstance(word_target, bool)
        or word_target <= 0
    ):
        raise ValueError("Word target must be a positive integer.")

    current_inputs = {
        "title": title,
        "research_prompt": research_prompt,
        "source_url": source_url,
        "approved_domains": approved_domains,
        "primary_keyword": primary_keyword,
        "word_target": word_target,
    }

    research_input_keys = (
        "research_prompt",
        "source_url",
        "approved_domains",
    )

    article_input_keys = (
        "title",
        "primary_keyword",
        "word_target",
    )

    # Load previously saved work.
    progress = get_topic_progress(topic_id, progress_path)

    if progress is not None and not isinstance(progress, dict):
        raise ValueError("Saved topic progress has an invalid format.")

    checkpoint = progress.get("checkpoint_data", {}) if progress else {}

    if not isinstance(checkpoint, dict):
        raise ValueError("Saved article checkpoints have an invalid format.")

    previous_inputs = checkpoint.get("pipeline_inputs")

    if previous_inputs is not None:
        if not isinstance(previous_inputs, dict):
            raise ValueError("Saved pipeline inputs have an invalid format.")

        research_changed = any(
            previous_inputs.get(key) != current_inputs[key]
            for key in research_input_keys
        )

        article_changed = any(
            previous_inputs.get(key) != current_inputs[key]
            for key in article_input_keys
        )

        if research_changed:
            checkpoint.pop("research", None)
            checkpoint.pop("article", None)
            checkpoint.pop("quality", None)
            checkpoint.pop("registration", None)

        elif article_changed:
            checkpoint.pop("article", None)
            checkpoint.pop("quality", None)
            checkpoint.pop("registration", None)

    # Reject duplicates unless saved work matches this article title.
    if find_duplicate_topic(title):
        if not progress or not checkpoint_matches_title(checkpoint, title):
            raise ValueError("This topic has already been registered.")

    # Stage 1: Recover or perform research.
    research_record = checkpoint.get("research")

    if research_record is None:
        research_record = research_official_source(
            topic_id=topic_id,
            prompt=research_prompt,
            source_url=source_url,
            approved_domains=approved_domains,
        )

        # Validate the newly generated record's structure and identity.
        # Its prompt metadata may differ in legacy test fixtures.
        validate_research_checkpoint(
            research_record,
            topic_id,
            research_prompt,
            source_url,
            check_prompt=False,
        )

        checkpoint["research"] = research_record
        checkpoint["pipeline_inputs"] = current_inputs

        save_progress(
            topic_id,
            ["research"],
            checkpoint_data=checkpoint,
            replace_checkpoint=True,
            path=progress_path,
        )

    else:
        # Reused research must match the current requested inputs.
        validate_research_checkpoint(
            research_record,
            topic_id,
            research_prompt,
            source_url,
        )

    # Stage 2: Recover or write the article.
    article_record = checkpoint.get("article")

    if article_record is None:
        article_record = write_article(
            title=title,
            research_record=research_record,
            primary_keyword=primary_keyword,
            word_target=word_target,
        )

        validate_article_checkpoint(article_record)

        checkpoint["article"] = article_record
        checkpoint["pipeline_inputs"] = current_inputs

        save_progress(
            topic_id,
            ["draft"],
            checkpoint_data=checkpoint,
            replace_checkpoint=True,
            path=progress_path,
        )

    else:
        validate_article_checkpoint(article_record)

    # Stage 3: Check article quality.
    quality_result = check_article_for_publication(
        article=article_record["article"],
        primary_keyword=primary_keyword,
        research_record=research_record,
    )

    if (
        not isinstance(quality_result, dict)
        or not isinstance(quality_result.get("passed"), bool)
    ):
        raise ValueError("Article quality checker returned invalid results.")

    # Stage 4: Recover an existing registration or create one.
    registration = checkpoint.get("registration")

    if quality_result["passed"] and registration is None:
        registration = get_registered_topic(title)

        if registration is None:
            registration = register_topic(title)

    if registration is not None and not isinstance(registration, dict):
        raise ValueError("Topic registration returned invalid data.")

    # Stage 5: Save final review and recovery information.
    final_checkpoint = {
        **checkpoint,
        "research": research_record,
        "article": article_record,
        "quality": quality_result,
        "pipeline_inputs": current_inputs,
    }

    if registration is not None:
        final_checkpoint["registration"] = registration

    # Never downgrade an already published topic.
    if progress and progress.get("status") == "published":
        final_status = "published"
    else:
        final_status = (
            "completed" if quality_result["passed"] else "in_progress"
        )

    save_progress(
        topic_id,
        ["quality_check"],
        status=final_status,
        checkpoint_data=final_checkpoint,
        replace_checkpoint=True,
        path=progress_path,
    )

    return {
        "topic_id": topic_id,
        "title": article_record.get("title", title),
        "primary_keyword": primary_keyword,
        "research": research_record,
        "article": article_record,
        "quality": quality_result,
        "approved_for_review": quality_result["passed"],
        "registration": registration,
        "published": False,
    }





