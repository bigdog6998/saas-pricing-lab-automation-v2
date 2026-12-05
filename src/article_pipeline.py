from .research_pipeline import research_official_source
from .article_writer import write_article
from .quality_checks import check_article_for_publication
from .topic_manager import find_duplicate_topic, register_topic


def create_article(
    topic_id: str,
    title: str,
    research_prompt: str,
    source_url: str,
    approved_domains: list[str],
    primary_keyword: str,
    word_target: int = 1800,
) -> dict:
    """Research, draft, check, and register an article without publishing it."""

    if not isinstance(topic_id, str) or not topic_id.strip():
        raise ValueError("A valid topic ID is required.")

    if not isinstance(title, str) or not title.strip():
        raise ValueError("A valid article title is required.")

    if not isinstance(research_prompt, str) or not research_prompt.strip():
        raise ValueError("A research prompt is required.")

    if not isinstance(source_url, str) or not source_url.strip():
        raise ValueError("An official source URL is required.")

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

    # Stage 1: Stop duplicate topics before doing research.
    if find_duplicate_topic(title):
        raise ValueError("This topic has already been registered.")

    # Stage 2: Research an approved official source.
    research_record = research_official_source(
        topic_id=topic_id,
        prompt=research_prompt,
        source_url=source_url,
        approved_domains=approved_domains,
    )

    # Stage 3: Draft the article using the research.
    article_record = write_article(
        title=title,
        research_record=research_record,
        primary_keyword=primary_keyword,
        word_target=word_target,
    )

    # Stage 4: Check article quality and source grounding.
    quality_result = check_article_for_publication(
        article=article_record["article"],
        primary_keyword=primary_keyword,
        research_record=research_record,
    )

    # Stage 5: Register only articles that pass the checks.
    registration = None

    if quality_result["passed"]:
        registration = register_topic(title)

    return {
        "topic_id": topic_id,
        "title": article_record["title"],
        "primary_keyword": primary_keyword,
        "research": research_record,
        "article": article_record,
        "quality": quality_result,
        "approved_for_review": quality_result["passed"],
        "registration": registration,
        "published": False,
    }

