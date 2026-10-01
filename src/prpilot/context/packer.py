import logging
import xml.etree.ElementTree as ET

from prpilot.context.models import PackedContext, SearchResult, Symbol

logger = logging.getLogger(__name__)


class ContextPacker:
    """Assembles context into a serialized string budget format."""

    def __init__(self, chars_per_token_estimate: float = 4.0):
        self.chars_per_token = chars_per_token_estimate

    def count_tokens(self, text: str) -> int:
        """Estimate token count based on character length heuristic."""
        return max(1, int(len(text) / self.chars_per_token))

    def pack(
        self,
        tree: list[str],
        symbols: dict[str, list[Symbol]],
        snippets: list[SearchResult],
        max_tokens: int,
    ) -> PackedContext:
        """
        Greedily packs context into a string format, prioritizing exact snippets,
        then symbol signatures, and finally the file tree, up to max_tokens.
        """
        root = ET.Element("context")

        current_tokens = self.count_tokens("<context></context>")

        # 1. Add snippets (Highest priority)
        if snippets:
            snippets_elem = ET.SubElement(root, "snippets")
            for snippet in snippets:
                snip_elem = ET.Element(
                    "snippet", file=snippet.file_path, line=str(snippet.line_number)
                )
                snip_elem.text = snippet.content

                # Check budget
                elem_str = ET.tostring(snip_elem, encoding="unicode")
                tokens = self.count_tokens(elem_str)
                if current_tokens + tokens > max_tokens:
                    break

                snippets_elem.append(snip_elem)
                current_tokens += tokens

        # 2. Add symbols (Medium priority)
        if symbols and current_tokens < max_tokens:
            symbols_elem = ET.SubElement(root, "symbols")
            for file_path, sym_list in symbols.items():
                file_elem = ET.Element("file", path=file_path)

                for sym in sym_list:
                    sym_node = ET.Element(
                        "symbol",
                        kind=sym.kind,
                        name=sym.name,
                        lines=f"{sym.start_line}-{sym.end_line}",
                    )

                    sig = ET.SubElement(sym_node, "signature")
                    sig.text = sym.signature

                    if sym.docstring:
                        doc = ET.SubElement(sym_node, "docstring")
                        doc.text = sym.docstring

                    for method in sym.methods:
                        meth = ET.SubElement(sym_node, "method", name=method.name)
                        meth_sig = ET.SubElement(meth, "signature")
                        meth_sig.text = method.signature

                    file_elem.append(sym_node)

                # Check budget
                elem_str = ET.tostring(file_elem, encoding="unicode")
                tokens = self.count_tokens(elem_str)
                if current_tokens + tokens > max_tokens:
                    break

                symbols_elem.append(file_elem)
                current_tokens += tokens

        # 3. Add file tree (Lowest priority)
        if tree and current_tokens < max_tokens:
            tree_elem = ET.SubElement(root, "tree")
            tree_text = "\n".join(tree)
            tree_elem.text = tree_text

            elem_str = ET.tostring(tree_elem, encoding="unicode")
            tokens = self.count_tokens(elem_str)
            if current_tokens + tokens > max_tokens:
                # Truncate tree text
                allowed_chars = int((max_tokens - current_tokens) * self.chars_per_token)

                # Account for xml tags length roughly
                tag_overhead = len(elem_str) - len(tree_text)
                allowed_chars -= tag_overhead

                if allowed_chars > 10:
                    tree_elem.text = tree_text[:allowed_chars] + "\n... (truncated)"
                else:
                    # Not enough room even for a tiny tree, drop it
                    root.remove(tree_elem)
                current_tokens = max_tokens
            else:
                current_tokens += tokens

        packed_str = ET.tostring(root, encoding="unicode")

        return PackedContext(content=packed_str, tokens_estimated=current_tokens)
