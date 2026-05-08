import re
import json

def parse_policy(filepath):
    with open(filepath, 'r', encoding='utf-8') as f:
        lines = f.readlines()

    policy = []
    current_section = None
    current_subsection = None
    content_buffer = []

    section_pattern = re.compile(r'^## (?:(\d+)\.\s+(.+)|Appendix ([A-Z])\s+[—-]+\s+(.+))')
    subsection_pattern = re.compile(r'^### ([A-Z\d][\w.]*)\s+(.+)')

    def flush_subsection():
        if current_subsection is not None:
            current_subsection['content'] = "\n".join(content_buffer).strip()
            content_buffer.clear()

    def flush_section():
        flush_subsection()
        if current_section is not None:
            policy.append(current_section)

    for line in lines:
        line = line.rstrip('\n')

        section_match = section_pattern.match(line)
        subsection_match = subsection_pattern.match(line)

        if section_match:
            flush_section()
            if section_match.group(1):
                section_id = section_match.group(1)
                section_title = section_match.group(2).strip()
            else:
                section_id = f"Appendix {section_match.group(3)}"
                section_title = section_match.group(4).strip()
            current_section = {
                "section": section_id,
                "title": section_title,
                "subsections": []
            }
            current_subsection = None

        elif subsection_match and current_section is not None:
            flush_subsection()
            current_subsection = {
                "id": subsection_match.group(1),
                "title": subsection_match.group(2).strip(),
                "content": ""
            }
            current_section['subsections'].append(current_subsection)

        else:
            if current_subsection is not None:
                content_buffer.append(line)

    flush_section()
    return policy


if __name__ == "__main__":
    policy = parse_policy('Policy.md')
    with open('PolicyContent.json', 'w', encoding='utf-8') as f:
        json.dump(policy, f, indent=2)
    print(f"Parsed {len(policy)} sections into PolicyContent.json")
