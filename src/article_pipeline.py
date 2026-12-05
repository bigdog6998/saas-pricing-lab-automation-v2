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

    # Load previously saved work.
    progress = get_topic_progress(topic_id, progress_path)
    checkpoint = progress.get("checkpoint_data", {}) if progress else {}

    if not isinstance(checkpoint, dict):
        raise ValueError("Saved article checkpoints have an invalid format.")

    # Reject duplicates unless this topic has saved recovery progress.
    if find_duplicate_topic(title) and not progress:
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

        save_progress(
            topic_id,
            ["research"],
            checkpoint_data={"research": research_record},
            path=progress_path,
        )

    if not isinstance(research_record, dict):
        raise ValueError("Saved research checkpoint is invalid.")

    # Stage 2: Recover or write the article.
    article_record = checkpoint.get("article")

    if article_record is None:
        article_record = write_article(
            title=title,
            research_record=research_record,
            primary_keyword=primary_keyword,
            word_target=word_target,
        )

        save_progress(
            topic_id,
            ["draft"],
            checkpoint_data={"article": article_record},
            path=progress_path,
        )

    if (
        not isinstance(article_record, dict)
        or not isinstance(article_record.get("article"), str)
        or not article_record["article"].strip()
    ):
        raise ValueError("Saved article checkpoint is invalid.")

    # Stage 3: Check article quality.
    quality_result = check_article_for_publication(
        article=article_record["article"],
        primary_keyword=primary_keyword,
        research_record=research_record,
    )

    # Stage 4: Recover an existing registration or create one.
    registration = checkpoint.get("registration")

    if quality_result["passed"] and registration is None:
        registration = get_registered_topic(title)

        if registration is None:
            registration = register_topic(title)

    # Stage 5: Save the final review and recovery information.
    final_checkpoint = {
        "research": research_record,
        "article": article_record,
        "quality": quality_result,
    }

    if registration is not None:
        final_checkpoint["registration"] = registration

    save_progress(
        topic_id,
        ["quality_check"],
        status="completed" if quality_result["passed"] else "in_progress",
        checkpoint_data=final_checkpoint,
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



