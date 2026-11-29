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

GitHub does not let that token tag a commit whose workflows differ from those on
`master`. A merge that changes one between the upload and the tag leaves the tag
to the maintainer, who pushes it by hand; the failed run says how. Once the tag
exists, the workflow token can create the Release, even though it could not
create the tag. A personal or app token with the `Workflows` permission would
avoid this, and was rejected: it is one more powerful secret on the publishing
path for a rare case, and the tags it created would start further publish runs.

Older runs are cancelled through the API (`scripts/release.py supersede`) rather
than by `concurrency`, which cannot tell a run waiting for approval from one that
is uploading: cancelling in progress would interrupt an upload, and not cancelling
would leave a stale build to be approved. A merge spares the run of a tag pushed by
hand for its own version, which nothing else would publish.
