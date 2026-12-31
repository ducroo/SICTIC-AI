from lib.datasets.source import list_source_files


class FakeStorage:
    def list_with_mtime(self, rel, *, recursive=False):
        return [
            (".DS_Store", 0.5),
            ("dealum/documents/Icon\r", 0.6),
            ("Icon", 0.7),
            ("application.md", 1.0),
            ("dealum/documents/deck.pdf", 2.0),
            ("dealum/documents/.DS_Store", 2.5),
            ("dealum/documents/logo.svg", 3.0),
            ("dealum/documents/logo.ai", 3.2),
            ("dealum/documents/brand.eps", 3.4),
            ("dealum/documents/screenshot.PNG", 4.0),
            ("dealum/manifest.json", 5.0),
            ("dealum/application.raw.json", 6.0),
            ("linkedin/founder.json", 7.0),
        ]


def test_list_source_files_ignores_assets_and_metadata():
    files = list_source_files(FakeStorage(), "storage/startups/sampleco/datasets")

    names = [name for name, _ in files]
    assert names == [
        "Icon",
        "application.md",
        "dealum/documents/deck.pdf",
        "linkedin/founder.json",
    ]
