;Header and description
(define (domain thor_laundry)

    (:requirements :strips :typing :adl)

    ; Begin types
    (:types
        agent room item
    )
    ; End types

    ; Begin predicates
    (:predicates
        (neighbor ?r1 - room ?r2 - room)
        (agent_at ?a - agent ?r - room)
        (item_at ?i - item ?r - room)
        (item_pickable ?i - item)
        (item_accessible ?i - item)
        (agent_loaded ?a - agent)
        (agent_has_item ?a - agent ?i - item)
        (item_openable ?i - item)
        (item_open ?i - item)
        (item_in ?i - item ?c - item)
        (item_inside ?i - item)
        (item_dirty ?i - item)
        (item_is_sink ?i - item)
        (item_on ?i1 - item ?i2 - item)
        (item_is_laundry_target ?i - item)
    )
    ; End predicates

    ; Begin actions
    (:action goto
        :parameters (?a - agent ?r1 - room ?r2 - room)
        :precondition (and
            (agent_at ?a ?r1)
            (neighbor ?r1 ?r2)
        )
        :effect (and
            (not(agent_at ?a ?r1))
            (agent_at ?a ?r2)
        )
    )

    (:action pick
        :parameters (?a - agent ?i - item ?r - room)
        :precondition (and
            (agent_at ?a ?r)
            (item_at ?i ?r)
            (item_accessible ?i)
            (item_pickable ?i)
            (not(item_inside ?i))
            (not(agent_loaded ?a))
        )
        :effect (and
            (agent_loaded ?a)
            (agent_has_item ?a ?i)
            (not(item_at ?i ?r))
        )
    )

    (:action drop
        :parameters (?a - agent ?i - item ?r - room)
        :precondition (and
            (agent_at ?a ?r)
            (agent_has_item ?a ?i)
        )
        :effect (and
            (item_at ?i ?r)
            (not(agent_loaded ?a))
            (not(agent_has_item ?a ?i))
        )
    )

    (:action open
        :parameters (?a - agent ?c - item ?r - room)
        :precondition (and
            (agent_at ?a ?r)
            (item_at ?c ?r)
            (item_openable ?c)
            (not(item_open ?c))
            (not(agent_loaded ?a))
        )
        :effect (and
            (item_open ?c)
        )
    )

    (:action close
        :parameters (?a - agent ?c - item ?r - room)
        :precondition (and
            (agent_at ?a ?r)
            (item_at ?c ?r)
            (item_open ?c)
            (not(agent_loaded ?a))
        )
        :effect (and
            (not(item_open ?c))
        )
    )

    (:action pick_from
        :parameters (?a - agent ?i - item ?c - item ?r - room)
        :precondition (and
            (agent_at ?a ?r)
            (item_at ?c ?r)
            (item_in ?i ?c)
            (item_open ?c)
            (item_pickable ?i)
            (not(agent_loaded ?a))
        )
        :effect (and
            (agent_loaded ?a)
            (agent_has_item ?a ?i)
            (not(item_in ?i ?c))
            (not(item_inside ?i))
            (not(item_at ?i ?r))
        )
    )

    (:action wash
        :parameters (?a - agent ?i1 - item ?i2 - item ?r - room)
        :precondition (and
            (agent_at ?a ?r)
            (item_at ?i2 ?r)
            (item_is_sink ?i2)
            (agent_has_item ?a ?i1)
            (item_dirty ?i1)
        )
        :effect (and
            (not(item_dirty ?i1))
        )
    )

    (:action place_on
        :parameters (?a - agent ?i1 - item ?i2 - item ?r - room)
        :precondition (and
            (agent_at ?a ?r)
            (item_at ?i2 ?r)
            (item_is_laundry_target ?i2)
            (agent_has_item ?a ?i1)
        )
        :effect (and
            (item_on ?i1 ?i2)
            (item_at ?i1 ?r)
            (not(agent_loaded ?a))
            (not(agent_has_item ?a ?i1))
        )
    )

    ; End actions
)