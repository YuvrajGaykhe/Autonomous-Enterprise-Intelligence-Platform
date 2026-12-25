/**
 * The account panel's glance and its sections on risk, support, projects and people (VS-03 plan
 * §2). Risk is always a word: this file shows no percentage.
 */

import { Link } from 'react-router';

import type { AccountView, AccountViewResponse } from '@/api/schemas/accounts';
import { useViewLinks } from '@/app/links';
import { COPY } from '@/copy';
import {
  ROLE_WORDS,
  SECTION_TITLES,
  briefIdOf,
  budgetWords,
  busiestWords,
  glanceWords,
  partyOf,
  peopleNames,
  projectEnd,
  projectStatus,
  roleEntity,
  stated,
} from '@/domain/account';
import { isRiskBand, labelFor } from '@/domain/pipeline';
import { RunAssessmentButton } from '@/hud/RunAssessmentControls';

import { AccountSection, Figures, NamedRecord, Words } from './AccountParts';
import { Facts, Section, mono } from './BriefDetail';
import { BandChip, DecisionStatusChip, ExecutiveBadge } from './chips';
import { RecordLink } from './evidence';
import { Labelled, ScrollTable } from './PipelineTables';

/** The band as its word, and the executive badge. Nothing at all before an assessment. */
function RiskChips({ risk }: { risk: AccountView['risk'] }) {
  if (!isRiskBand(risk.band)) return null;
  return (
    <span className="inline-flex flex-wrap gap-1">
      <BandChip band={risk.band} />
      {risk.executive_worthy === true && <ExecutiveBadge />}
    </span>
  );
}

export function GlanceSection({ view }: { view: AccountView }) {
  const { customer, scope } = view;
  return (
    <Section id="account-glance" title="At a glance">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <h3 className="text-xl font-semibold">{customer.name}</h3>
        <RecordLink entity="customers" id={customer.id} sourceSystem={scope.source_system} />
      </div>
      <Figures
        items={[
          ['Segment', stated(customer.segment)],
          ['Industry', stated(customer.industry)],
          ['Status', stated(customer.status)],
          ['Customer since', stated(customer.since)],
          ['as_of', scope.as_of],
        ]}
      />
      <Facts
        rows={view.glance.map((entry) => [
          SECTION_TITLES[entry.section],
          <span key={entry.section} className="flex flex-wrap items-center gap-x-2 gap-y-1">
            {entry.section === 'risk' && <RiskChips risk={view.risk} />}
            <span>
              <Words>{glanceWords(view, entry)}</Words>
            </span>
          </span>,
        ])}
      />
    </Section>
  );
}

type Brief = AccountView['risk']['briefs'][number];

function BriefItem({ brief, id }: { brief: Brief; id: string | null }) {
  const links = useViewLinks();
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <DecisionStatusChip status={brief.decision_status} />
      {id === null ? (
        <span>This brief cannot be opened: the API stated no id for it.</span>
      ) : (
        <Link className="underline" to={links.brief(id)}>
          Open the brief
        </Link>
      )}
      <span className={`${mono} text-muted-foreground`}>policy {brief.policy_version}</span>
    </li>
  );
}

export function RiskSection({ response }: { response: AccountViewResponse }) {
  const { risk } = response.view;
  return (
    <Section id="account-risk" title={SECTION_TITLES.risk}>
      {risk.state === 'UNASSESSED' ? (
        <>
          <p className="text-sm">{COPY.accountUnassessed}</p>
          <RunAssessmentButton />
        </>
      ) : (
        <>
          <Facts
            rows={[
              ['Band', <RiskChips key="b" risk={risk} />],
              [
                'Rules satisfied',
                risk.satisfied_rules.length === 0 ? (
                  'none'
                ) : (
                  <ul key="r" className={`${mono} flex flex-wrap gap-x-3`}>
                    {risk.satisfied_rules.map((rule) => (
                      <li key={rule} className="whitespace-nowrap">
                        {rule}
                      </li>
                    ))}
                  </ul>
                ),
              ],
              [
                'Brief',
                risk.briefs.length === 0 ? (
                  'none'
                ) : (
                  <ul key="d" className="space-y-1">
                    {risk.briefs.map((brief) => (
                      <BriefItem
                        key={brief.payload_hash}
                        brief={brief}
                        id={briefIdOf(response.references, brief.payload_hash)}
                      />
                    ))}
                  </ul>
                ),
              ],
            ]}
          />
          <p className="text-xs text-muted-foreground">{COPY.bandLegend}</p>
        </>
      )}
    </Section>
  );
}

export function SupportSection({ view }: { view: AccountView }) {
  const { counts, busiest_window: busiest, policy_escalation: escalated, tickets } = view.support;
  return (
    <AccountSection view={view} name="support">
      <Figures
        items={[
          ['Tickets', counts.total],
          ['Open', counts.open],
          ['Open, high priority', counts.open_high_priority],
          ['High priority in all', counts.high_priority_total],
          ['SLA breaches', counts.sla_breaches],
          ['SLA breaches, open and high priority', counts.open_high_priority_sla_breaches],
        ]}
      />
      <p className="text-sm">
        <Words>{busiestWords(busiest)}</Words>
      </p>
      <p className="text-sm">
        The support escalation policy is {escalated ? 'active' : 'not active'} for this customer.
      </p>
      <ScrollTable
        caption="Tickets"
        columns={[
          { label: 'Ticket' },
          { label: 'State' },
          { label: 'Priority' },
          { label: 'Category' },
          { label: 'Raised', numeric: true },
          { label: 'Resolved', numeric: true },
          { label: 'Assignee' },
        ]}
        rows={tickets.map((ticket) => ({
          key: ticket.id,
          cells: [
            <Labelled
              key="t"
              label={ticket.subject ?? 'No subject stated'}
              id={
                <RecordLink
                  entity="support_tickets"
                  id={ticket.id}
                  sourceSystem={view.scope.source_system}
                />
              }
            />,
            ticket.state === 'OPEN' ? 'Open' : 'Resolved',
            stated(ticket.priority),
            stated(ticket.category),
            ticket.created,
            ticket.resolved ?? 'Not yet',
            <Labelled key="a" {...partyOf(view, 'support_tickets', ticket.id, ticket.assignee)} />,
          ],
        }))}
      />
    </AccountSection>
  );
}

export function ProjectsSection({ view }: { view: AccountView }) {
  return (
    <AccountSection view={view} name="projects">
      <ul className="space-y-2">
        {view.projects.projects.map((project) => {
          const lead = partyOf(view, 'projects', project.id, project.lead);
          return (
            <li key={project.id} className="space-y-2 rounded-lg border p-3">
              <NamedRecord
                name={project.name}
                entity="projects"
                id={project.id}
                sourceSystem={view.scope.source_system}
              />
              <Facts
                rows={[
                  ['Status', projectStatus(project)],
                  ['Planned start', stated(project.start_date)],
                  ['Planned end', projectEnd(project)],
                  ['Budget', budgetWords(project)],
                  [
                    'Lead',
                    <span key="l">
                      {lead.label}{' '}
                      <span className={`${mono} text-muted-foreground`}>{lead.id}</span>
                    </span>,
                  ],
                ]}
              />
            </li>
          );
        })}
      </ul>
    </AccountSection>
  );
}

export function PeopleSection({ view }: { view: AccountView }) {
  const source = view.scope.source_system;
  const names = peopleNames(view);
  return (
    <AccountSection view={view} name="people">
      <ScrollTable
        caption="People on this account"
        columns={[
          { label: 'Person' },
          { label: 'Roles' },
          { label: 'Title' },
          { label: 'Department' },
          { label: 'Status' },
        ]}
        rows={view.people.people.map((person) => ({
          key: person.id,
          cells: [
            <Labelled
              key="p"
              label={person.name}
              id={<RecordLink entity="employees" id={person.id} sourceSystem={source} />}
            />,
            <ul key="r" className="min-w-32 space-y-0.5">
              {person.roles.map((role) => (
                <li key={role.role} className="flex flex-wrap items-baseline gap-x-2">
                  <span>{ROLE_WORDS[role.role]} of</span>
                  {role.of.map((id) => (
                    <RecordLink key={id} entity={roleEntity(role)} id={id} sourceSystem={source}>
                      {role.role === 'MANAGER' ? labelFor(id, names) : id}
                    </RecordLink>
                  ))}
                </li>
              ))}
            </ul>,
            stated(person.title),
            stated(person.department),
            stated(person.status),
          ],
        }))}
      />
    </AccountSection>
  );
}
