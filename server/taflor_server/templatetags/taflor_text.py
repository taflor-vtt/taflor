"""Template filters for running text: ``{% filter one_full_stop %}`` around a sentence that may
end on an abbreviation."""

from django import template

register = template.Library()


@register.filter(is_safe=True)
def one_full_stop(text):
    """``text`` with one full stop where a sentence ends on an abbreviation's, such as an English
    time ("It works until 4:58 p.m.."): the abbreviation's full stop ends the sentence. An
    ellipsis stays as it is."""
    text = str(text)
    end = len(text.rstrip())
    if text[:end].endswith("..") and not text[:end].endswith("..."):
        return text[: end - 1] + text[end:]
    return text
