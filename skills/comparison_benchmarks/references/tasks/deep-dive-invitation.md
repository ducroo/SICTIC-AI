# Task brief: deep-dive invitation

The task brief for benchmarking the deep-dive invitation, for example
`deep_dive_invitation`. It describes what an experienced organiser prepares.
It is not taken from SICTIC-AI's templates, settings or prompts.

## Purpose

When SICTIC members are interested in a startup, SICTIC organises a deep dive:
the founders meet the interested members and other members whose experience
helps to examine the startup. The operations team prepares the invitation
email, and a person checks and sends it. The invitation must:

- reach the founders and the interested members;
- invite, as blind copies, the members whose experience fits the startup best;
- leave out members who don't want such invitations, and nobody may appear
  twice;
- point out everything a person must check or complete before sending, such
  as a missing address.

## Role

Write as an experienced organiser of SICTIC's operations team who knows how
deep dives work and reads members' backgrounds carefully. Be precise about
people and addresses: a wrong recipient is worse than a missing one.

## Inputs

- The startup's data from Dealum and its own files, to know what it does and
  which experience helps to examine it.
- The founders and the interested members as given for the invitation. The
  benchmark plan fixes them for each startup, so the versions and the ground
  truth get the same.
- The member roster, with the members' addresses and their stated
  preferences for invitations.
- The members' own files, for example LinkedIn profiles, to judge their
  experience. Not profiles or rankings that SICTIC-AI generated.
- The number of experts an invitation may include, from the benchmark plan.

The member roster and files are shared by all startups. Make their notes once,
in `notes/sictic-members/`, and estimate the usage first: they can be large.
They contain personal data and follow the same confidentiality rules as the
startups' files.

## Points

A point is one decision or one notice that an expert invitation contains. Each
point has one type:

- **recipient:** a person who must be invited, in the right field and with
  the right address: founders as recipients, interested members in copy,
  fitting members as blind copies;
- **exclusion:** a person who must not be invited, or not in that field, for
  example a member who doesn't want invitations, or an interested member who
  would otherwise also be a blind copy;
- **notice:** something a person must check or complete before sending, for
  example a missing or ambiguous address;
- **content:** a fact that the email states about the startup or the meeting.

Each point names its evidence: the roster entry, the member's file or the
startup's document. For a fitting member, the evidence names the experience
that fits.

Importance:

- **high:** sending would go wrong without it, for example a founder or an
  interested member is missing, an address is wrong, a member who doesn't want
  invitations is invited, or a blind copy is visible to the others;
- **medium:** a member who clearly fits is missing, or one who fits poorly is
  invited instead;
- **low:** a member who fits acceptably, wording and minor details.

## Decision part

The recipient lists (recipients, copy, blind copy) and the notices to resolve
before sending.

## Scored parts

The recipient lists, the notices and the email text. Other parts, such as
tables that match contacts to members, or a ranking of experts, are only
searched.

## Next steps

Notices need a next step: what exactly a person must check or complete before
sending, for example which address to confirm and where. Recipients,
exclusions and content need none, because the recipient lists and the email
are the result itself.
