# Sample corpus

Place owner-approved, publicly published PDF, DOCX, TXT, or Markdown documents here. The playground loads the first files in filename order that fit the remaining session slots.

Record the document provenance and terms in [SOURCES.md](SOURCES.md). To fetch copies locally, create an ignored samples/sources.csv with the header filename,url and one approved URL per row. Run python scripts/fetch_samples.py from the repository root.

Add corresponding document names and page numbers to evals/testset.jsonl before running a public-corpus evaluation. Keep downloaded documents out of Git.
