# The release tag is created after the upload

A PyPI release cannot be overwritten, and a tag that exists means a version was
released, so a merge into `master` with an untagged version publishes first, after
the approval of the `pypi` environment, and creates the tag and the GitHub Release
only once PyPI has accepted the files. A rejected release therefore leaves nothing
behind. The price is that an upload can succeed with no tag: only a re-run, or a
tag pushed by hand, completes it, and a later merge fails instead of tagging a
commit that may not be the one uploaded. All of this stays in `publish.yml`,
because PyPI trusts that file and a tag created with the workflow token starts no
other.

Older runs are cancelled through the API (`scripts/release.py supersede`) rather
than by `concurrency`, which cannot tell a run waiting for approval from one that
is uploading: cancelling in progress would interrupt an upload, and not cancelling
would leave a stale build to be approved. A merge spares the run of a tag pushed by
hand for its own version, which nothing else would publish.
