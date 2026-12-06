#!/bin/sh
# Fills the operator's address and phone number into the legal pages when the container starts.
# The repository and the image hold only the placeholders ${TAFLOR_LEGAL_STREET},
# ${TAFLOR_LEGAL_PLACE} (postcode and town) and ${TAFLOR_LEGAL_PHONE}. The deployment passes the
# values as environment variables (website/deploy/deployment.yml, from the .env next to
# deploy.sh). The nginx image runs this from /docker-entrypoint.d/ before nginx starts. Without a
# value the container stops, so the pages never go out with a placeholder.
set -eu

root="${TAFLOR_HTML_ROOT:-/usr/share/nginx/html}"
pages="impressum imprint datenschutz privacy"

for name in TAFLOR_LEGAL_STREET TAFLOR_LEGAL_PLACE TAFLOR_LEGAL_PHONE; do
    eval "value=\${$name:-}"
    if [ -z "$value" ]; then
        echo "legal.sh: $name is not set, the legal pages would be incomplete." >&2
        exit 1
    fi
done

# HTML-escaped, then escaped for a sed replacement with | as the delimiter.
replacement() {
    printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g' -e 's/[\\|&]/\\&/g'
}
street="$(replacement "$TAFLOR_LEGAL_STREET")"
place="$(replacement "$TAFLOR_LEGAL_PLACE")"
phone="$(replacement "$TAFLOR_LEGAL_PHONE")"

for page in $pages; do
    file="$root/$page/index.html"
    sed -i \
        -e "s|\${TAFLOR_LEGAL_STREET}|$street|g" \
        -e "s|\${TAFLOR_LEGAL_PLACE}|$place|g" \
        -e "s|\${TAFLOR_LEGAL_PHONE}|$phone|g" \
        "$file"
    if grep -q '\${TAFLOR_LEGAL_' "$file"; then
        echo "legal.sh: $file still has a placeholder." >&2
        exit 1
    fi
done
