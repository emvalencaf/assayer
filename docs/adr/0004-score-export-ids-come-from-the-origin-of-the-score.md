# Score export ids come from the origin of the Score, not its position

An export id must stay the same when `Experiment.scores` is reordered or
filtered, and re-exporting an Experiment must update what earlier versions
wrote instead of duplicating it. Earlier ids numbered the Scores sharing target,
target id, metric and Field. In a complete Experiment that number equals the
repetition, so a trajectory Score now uses its `repetition` in that place, and
its id is unchanged. A step Score adds its Case and repetition only when its
Step id repeats in the Experiment, so ids over unique Step ids are unchanged
too.

Two markers keep ids distinct in the remaining cases: `again` and a number for
further Scores of the same origin, and `unrepeated` for a Score whose id takes
no origin while another Score of its key does.

The cost: an id depends on what else is in the Experiment. It differs from
earlier exports when a repetition lacks a Score, and the `unrepeated` marker
comes and goes with the other Scores of the key. A change to this scheme makes
a re-export add new Scores in the backend beside the old ones.
