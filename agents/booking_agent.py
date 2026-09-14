"""LangGraph-based booking agent with state-driven conversation flow."""

from typing import TypedDict, Annotated, List, Optional
from datetime import datetime

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import interrupt, Command
from langchain_ollama import ChatOllama

from services.doctor_service import get_specialities_list, get_doctor_info, generate_time_slots
# from services.booking_service import get_available_slots, confirm_booking
from services.booking_service import confirm_booking
from services.calendar_service import create_calendar_artifact
from services.notification_service import send_booking_notifications
from services.i18n_service import detect_language_from_text, tr
from services.messaging_service import parse_incoming_message, format_outgoing_message
from data.db import get_customer_by_phone, get_customer_preferences

import logging
log = logging.getLogger("booking_agent")

from carekit.intent import classify
from carekit.routing import deterministic_intent, parse_route

class BookingState(TypedDict):
    """State for the booking conversation."""
    messages: List[dict]
    stage: str  # greeting, select_speciality, select_doctor, select_slot, confirm, completed
    selected_speciality: Optional[str]
    selected_doctor: Optional[dict]
    selected_date: Optional[str]
    selected_slot: Optional[str]
    customer_name: Optional[str]
    customer_phone: Optional[str]
    booking_id: Optional[str]
    language: str
    messaging_channel: str
    available_options: List[str]  # For clickable UI options
    last_interrupt_message: Optional[str] # To track the last interrupt prompt


def create_initial_state():
    """Create initial state for the conversation."""
    return {
        "messages": [],
        "stage": "greeting",
        "selected_speciality": None,
        "selected_doctor": None,
        "selected_date": None,
        "selected_slot": None,
        "customer_name": None,
        "customer_phone": None,
        "booking_id": None,
        "language": "en",
        "messaging_channel": "web",
        "available_options": []
    }


def call_llm(
    system_prompt: str,
    user_prompt: str,
    *,
    model: str = "llama3.2:1b",
    temperature: float = 0.7,
    max_tokens: int = 50,
) -> str:
    """Centralised LLM call. Delegates to carekit.llm, which adds a timeout,
    bounded retries with jittered backoff, and an explicit success/failure
    result instead of collapsing every error into an empty string.

    The return type stays `str` so existing callers are unchanged, but a
    failure is now LOGGED as a failure rather than silently looking like the
    model produced nothing.
    """
    from carekit.llm import get_client

    result = get_client().complete(
        system_prompt, user_prompt,
        model=model, temperature=temperature, max_tokens=max_tokens,
    )
    if not result.ok:
        log.warning("LLM call failed after %d attempt(s): %s", result.attempts, result.error)
        return ""
    log.debug("LLM ok in %.0fms: %s", result.latency_ms, result.text[:80])
    return result.text


def is_message_on_topic(
    conversation_snippet,
    current_stage: str,
    k: int = 4
) -> bool:
    """Guardrail: is this conversation still clinic business?

    Delegates to carekit.intent.classify, which decides the easy cases in code
    and only asks the model about the genuinely ambiguous middle.

    The original version sent everything to llama3.2:1b and did
    `result == "yes"`. Measured against the router golden set, that classifier
    answered "no" to EVERY message -- including "book me in for dermatology" --
    so the off-topic branch fired constantly and the conversation could never
    advance. Router accuracy on forward-moving messages was 0.000.

    It also failed CLOSED. For a booking bot the asymmetry runs the other way:
    one off-topic message slipping through costs a sentence; blocking a real
    booking request loses the patient.
    """
    if not conversation_snippet:
        return True

    text = conversation_snippet if isinstance(conversation_snippet, str) else "\n".join(
        m.get("content", "") for m in conversation_snippet if isinstance(m, dict)
    )
    # Only the user's own words matter for intent; the assistant's prompts are
    # full of clinic vocabulary and would make everything look on-topic.
    user_lines = [ln.split("USER:", 1)[1] for ln in text.splitlines() if ln.strip().upper().startswith("USER:")]
    subject = " ".join(user_lines) if user_lines else text

    def _ask(msg: str, stage: str) -> str:
        return call_llm(
            system_prompt=(
                "You are an intent classifier for a medical clinic booking system.\n"
                "Answer with one word only: yes or no.\n"
                "yes = the message is about appointments, doctors, symptoms, dates or times.\n"
                "no  = the message is about an unrelated topic.\n\n"
                "Examples:\n"
                "  'I want to see a cardiologist' -> yes\n"
                "  'who won the football' -> no\n"
                "  'is 3pm free' -> yes\n"
                "  'tell me a joke' -> no"
            ),
            user_prompt=f"Message: {msg}\nAnswer:",
            max_tokens=4,
            temperature=0.0,
        )

    on_topic, reason = classify(subject, current_stage=current_stage, llm_fn=_ask)
    log.debug("intent: on_topic=%s reason=%s", on_topic, reason)
    return on_topic


# Define valid routes for each stage (used to prevent invalid routing)
VALID_ROUTES_PER_STAGE = {
    "greeting": {"greeting", "select_speciality", "cancelled"},
    "select_speciality": {"select_speciality", "select_doctor"},
    "select_doctor": {"select_date"},  # This node always goes to select_date
    "select_date": {"select_date", "select_slot"},
    "select_slot": {"select_slot", "confirm"},
    "confirm": {"confirm", "collect_details", "cancelled", "select_slot"},
    "collect_details": {"collect_details", "completed"}
}


def llm_router(state: BookingState, k=4) -> str:
    """
    Routes the conversation based on user intent while enforcing guardrails.
    
    Logic:
    1. Check if message is on-topic; if not, add guardrail response and stay in current stage
    2. Route based on stage-specific logic
    3. Validate route is allowed for current stage; if not, default to current stage
    """
    current_stage = state.get("stage", "greeting")
    messages = state.get("messages", [])
    recent_messages = messages[-k:]
    conversation_snippet = "\n".join(
            f"{m['role'].upper()}: {m['content']}"
            for m in recent_messages)
    
    # ===== STATE-BASED BYPASS: Route based on state logic before calling LLM =====
    # If a specialty is already selected, move to doctor selection automatically
    if current_stage == "select_speciality" and state.get("selected_speciality"):
        print(f"State-based bypass: specialty '{state['selected_speciality']}' selected. Moving to select_doctor.")
        return "select_doctor"
    
    # If a date and slot are already selected, move to confirmation
    if current_stage == "select_date" and state.get("selected_date"):
        return "select_slot"
    
    if current_stage == "select_slot" and state.get("selected_slot"):
        return "confirm"
            
    # ===== DETERMINISTIC OVERRIDES =====
    # Deliberately BEFORE the off-topic guardrail. A cancellation is not
    # off-topic, and the guardrail returns `current_stage`, which would swallow
    # it. Ordering inside a guard chain is load-bearing: this exact bug scored
    # 0.667 on cancellation until the two were swapped.
    valid_routes = VALID_ROUTES_PER_STAGE.get(current_stage, {current_stage})
    last_user = next((m["content"] for m in reversed(messages)
                      if m.get("role") == "user"), "")
    forced = deterministic_intent(last_user, valid_routes)
    if forced:
        log.info("deterministic route: %s (stage=%s)", forced, current_stage)
        return forced

    # ===== GUARDRAIL: Off-Topic Detection =====
    if state["messages"] and not is_message_on_topic(conversation_snippet, current_stage, k=k):
        try:
            response = call_llm(
                system_prompt="""You are a friendly clinic booking assistant.
                When users ask off-topic questions, politely decline and redirect to booking.
                Keep response to 1-2 sentences. Be warm and helpful.""",
                user_prompt=f"""User asked something off-topic: "{conversation_snippet}"
                Generate a redirect response that politely declines and asks if they want to continue booking.""",
                max_tokens=50
            )
            off_topic_response = response.strip()
            print(f"Generated off-topic response: {off_topic_response}")
        except:
            off_topic_response = "I'm sorry, I can only help with clinic bookings. Would you like to continue with your appointment?"
        
        state["messages"].append({
            "role": "assistant",
            "content": off_topic_response
        })
        return current_stage  # Stay in current stage

    # ===== ROUTING LOGIC: Route based on current stage and user message =====
    routing_prompts = {
        "greeting": f"""Analyze the conversation:
        {conversation_snippet}
        
        Does the user want to book an appointment or continue with a booking? 
        Respond with ONLY: 
        - 'select_speciality' if they want to book or start the process.
        - 'cancelled' if they explicitly want to stop.
        - 'greeting' if they are just saying hi or being conversational without a clear intent yet.""",

        "select_speciality": f"""Analyze the conversation:
        {conversation_snippet}
        
        Has a medical specialty been successfully identified or chosen from the available list? 
        (Current specialty in state: {state['selected_speciality'] or 'None'})
        
        Respond with ONLY: 'select_doctor' if chosen, 'select_speciality' if not yet clear.""",

        "select_date": f"""Analyze the conversation:
        {conversation_snippet}
        
        Has a date been chosen for the appointment?
        (Current date in state: {state['selected_date'] or 'None'})
        
        Respond with ONLY: 'select_slot' if chosen, 'select_date' if not yet clear.""",

        "select_slot": f"""Analyze the conversation:
        {conversation_snippet}
        
        Has a specific time slot been selected?
        (Current slot in state: {state['selected_slot'] or 'None'})
        
        Respond with ONLY: 'confirm' if selected, 'select_slot' if not yet clear.""",

        "confirm": f"""Analyze the user's response: "{conversation_snippet}"
                    Does the user want to proceed with this appointment? 
                    Respond with ONLY: 
                    - 'collect_details' if they say yes, okay, confirm, or agree.
                    - 'cancelled' if they say no, cancel, or stop.
                    - 'select_slot' if they want to change the time or pick a different slot.
                    - 'confirm' if it is unclear and you need to ask again.
                    """
            }

    # If no routing prompt for this stage, return current stage (node handles transitions)
    if current_stage not in routing_prompts:
        return current_stage

    raw = call_llm(
        system_prompt=(
            "You are a routing classifier for a clinic booking assistant.\n"
            "Reply with EXACTLY ONE route name and nothing else.\n"
            f"Valid routes here: {', '.join(sorted(valid_routes))}\n"
            "No bullets, no explanation, no punctuation."
        ),
        user_prompt=routing_prompts[current_stage],
        max_tokens=12,
        temperature=0.0,          # routing is a classification, not a creative task
    )

    # Parse leniently, validate strictly. `parse_route` only ever returns a
    # member of `valid_routes` or the current stage, so the state machine can
    # never be driven into an illegal transition by model output.
    route, reason = parse_route(raw, valid_routes, current=current_stage)
    log.debug("route %r -> %s (%s)", raw[:60], route, reason)
    return route


def greeting_node(state: BookingState) -> BookingState:
    """Greets the user and pauses to see if they want to book."""
    state["stage"] = "greeting"
    
    # Default message
    msg = "👋 " + tr(state.get("language", "en"), "welcome")
    
    # If there's user input, use LLM to respond friendly
    if state["messages"] and state["messages"][-1]["role"] == "user":
        conversation_snippet = "\n".join(
            f"{m['role'].upper()}: {m['content']}"
            for m in state["messages"][-2:]
        )
        try:
            response = call_llm(
                system_prompt="""You are a friendly clinic booking assistant for CarePlus Clinic.
                Respond naturally to the user's greeting and ask if they'd like to book an appointment.
                Keep it to 1 sentence.""",
                user_prompt=f"Recent conversation:\n{conversation_snippet}\nAssistant:",
                max_tokens=50
            )
            llm_msg = response.strip()
            if llm_msg:
                msg = llm_msg
        except:
            pass

    # If this is the first time in this node (no messages yet or last message was user)
    if not state["messages"] or state["messages"][-1]["role"] != "assistant":
        state["messages"].append({
            "role": "assistant", 
            "content": msg,
            "options": [tr(state.get("language", "en"), "book_appointment")]
        })
    
    user_input = interrupt({
        "role": "assistant",
        "content": msg,
        "available_options": [tr(state.get("language", "en"), "book_appointment")]
    })
    state["messages"].append({"role": "user", "content": user_input})
    return state


def select_speciality_node(state: BookingState) -> BookingState:
    """Handle speciality selection."""
    state["stage"] = "select_speciality"
    specialities = get_specialities_list()
    msg = tr(state.get("language", "en"), "choose_speciality")

    # Only append the prompt if it's not already the last message
    # or if the last message wasn't an "unknown" error message which already serves as a prompt
    last_msg = state["messages"][-1]["content"] if state["messages"] else ""
    if last_msg != msg and "didn't recognize" not in last_msg.lower():
        state["messages"].append({
            "role": "assistant",
            "content": msg,
            "options": specialities
        })

    raw_user_input = interrupt({
        "role": "assistant",
        "content": msg,
        "available_options": specialities
    })
    
    prompt = f"""Extract the medical speciality from: "{raw_user_input}"
    Available specialities: {', '.join(specialities)}
    Return ONLY the exact name from the list or "UNKNOWN"."""
    
    try:
        response = call_llm(
            system_prompt="You extract information from messages.",
            user_prompt=prompt,
            max_tokens=30
        )
        extracted = response.strip()

        selected = None
        for spec in specialities:
            if spec.lower() in extracted.lower() or extracted.lower() in spec.lower():
                selected = spec
                break
        
        if selected:
            state["selected_speciality"] = selected
            state["messages"].append({"role": "user", "content": raw_user_input})
        else:
            state["messages"].append({
                "role": "assistant", 
                "content": tr(
                    state.get("language", "en"),
                    "unrecognized_speciality",
                    specialities=", ".join(specialities),
                )
            })
    except Exception as e:
        print(f"Extraction error: {e}")

    return state


def select_doctor_node(state: BookingState) -> BookingState:
    """Identify the doctor and move to slot selection."""
    speciality = state["selected_speciality"]
    doctor = get_doctor_info(speciality)
    
    if not doctor:
        state["messages"].append({
            "role": "assistant",
            "content": tr(state.get("language", "en"), "no_doctor")
        })
        state["stage"] = "select_speciality"
        return state
    
    state["selected_doctor"] = doctor
    state["stage"] = "select_date"
    return state

def select_date_node(state: BookingState) -> BookingState:
    """Handle date selection using interrupt and LLM extraction."""
    state["stage"] = "select_date"
    doctor = state["selected_doctor"]

    
    
    # Simple date options for demo
    today = datetime.now().strftime("%Y-%m-%d")
    tomorrow = (datetime.now().replace(day=datetime.now().day + 1)).strftime("%Y-%m-%d")
    available_dates = ["Today", "Tomorrow"]

    title = f"We have {state['selected_speciality']}, {doctor['doctor_name']}. When would you like to visit? We have slots for Today ({today}) and Tomorrow ({tomorrow})."
    if not state["messages"] or state["messages"][-1]["content"] != title:
        state["messages"].append({
            "role": "assistant",
            "content": title,
            "options": available_dates
        })
    raw_user_input = interrupt({
        "role": "assistant",
        "content": title,
        "available_options": available_dates
    })

    prompt = f"""Extract the date from: "{raw_user_input}"
    Relative references: Today is {today}, Tomorrow is {tomorrow}.
    Respond with ONLY the date in YYYY-MM-DD format or "UNKNOWN"."""

    try:
        response = call_llm(
            system_prompt="You extract dates from messages.",
            user_prompt=prompt,
            max_tokens=20
        )
        extracted = response.strip()

        # Simple mapping for common inputs if LLM output is slightly off
        if "today" in raw_user_input.lower():
            selected = today
        elif "tomorrow" in raw_user_input.lower():
            selected = tomorrow
        else:
            selected = extracted if extracted != "UNKNOWN" else None

        if selected:
            state["selected_date"] = selected
            state["messages"].append({"role": "user", "content": raw_user_input})
        else:
            state["messages"].append({
                "role": "assistant",
                "content": tr(state.get("language", "en"), "date_not_understood")
            })
    except Exception as e:
        print(f"Date extraction error: {e}")

    return state


def select_slot_node(state: BookingState) -> BookingState:
    """Handle time slot selection using interrupt and LLM extraction."""
    state["stage"] = "select_slot"
    doctor = state["selected_doctor"]
    available_slots = generate_time_slots(doctor["office_timing"])

    message = f"Pick a slot: {', '.join(available_slots)}"

    if state["messages"][-1]["content"] != message:
        state["messages"].append({
            "role": "assistant",
            "content": message,
            "options": available_slots
        })

    raw_user_input = interrupt({
        "role": "assistant",
        "content": message,
        "available_options": available_slots
    })

    prompt = f"""Extract the time slot from: "{raw_user_input}"
    Available: {', '.join(available_slots)}
    Respond with ONLY the exact time slot or "UNKNOWN"."""

    try:
        response = call_llm(
            system_prompt="You extract time slots from messages.",
            user_prompt=prompt,
            max_tokens=20
        )
        extracted = response.strip()

        selected = next((s for s in available_slots if s.lower() in extracted.lower()), None)

        if selected:
            state["selected_slot"] = selected
            state["messages"].append({"role": "user", "content": raw_user_input})
        else:
            state["messages"].append({
                "role": "assistant",
                "content": tr(state.get("language", "en"), "slot_not_understood")
            })
    except Exception as e:
        print(f"Slot extraction error: {e}")

    return state


def confirm_node(state: BookingState) -> BookingState:
    """Handle confirmation stage."""
    state["stage"] = "confirm"
    doctor = state["selected_doctor"]
    slot = state["selected_slot"]
    date = state["selected_date"] or "Today"
    
    message = f"""Review your appointment:

**Doctor:** {doctor['doctor_name']}
**Speciality:** {doctor['speciality']}
**Date:** {date}
**Time:** {slot}

{tr(state.get('language', 'en'), 'confirm_or_cancel')}"""
    
    options = ["Confirm", "Cancel", "Change Slot"]

    # Ensure the confirmation message is in history before interrupting
    if not state["messages"] or state["messages"][-1].get("content") != message:
        state["messages"].append({
            "role": "assistant", 
            "content": message,
            "options": options
        })

    user_choice = interrupt({
        "role": "assistant",
        "content": message,
        "available_options": options
    })

    state["messages"].append({
        "role": "user",
        "content": user_choice
    })
    
    return state


def collect_details_node(state: BookingState) -> BookingState:
    """Collect patient details before final booking."""
    
    msg_name = tr(state.get("language", "en"), "ask_name")
    if state["messages"][-1]["content"] != msg_name:
        state["messages"].append({"role": "assistant", "content": msg_name})
    name = interrupt(msg_name)
    state["messages"].append({"role": "user", "content": name})

    msg_phone = tr(state.get("language", "en"), "ask_phone")
    if state["messages"][-1]["content"] != msg_phone:
        state["messages"].append({"role": "assistant", "content": msg_phone})
    phone = interrupt(msg_phone)
    state["messages"].append({"role": "user", "content": phone})

    state["customer_name"] = name
    state["customer_phone"] = phone
    state["stage"] = "completed"

    return state


def completed_node(state: BookingState) -> BookingState:
    """Finalize booking and insert into database."""
    state["stage"] = "completed"
    doctor = state["selected_doctor"]
    slot = state["selected_slot"]
    date = state["selected_date"]
    name = state["customer_name"]
    phone = state["customer_phone"]

    # 🔥 REAL DATABASE INSERT
    booking_id = confirm_booking(
        doctor_id=doctor["doctor_id"],
        customer_name=name,
        customer_phone=phone,
        time_slot=slot,
        appointment_date=date
    )

    customer = get_customer_by_phone(phone)
    preferences = get_customer_preferences(customer[0]) if customer else {
        "preferred_channels": ["sms", "whatsapp"],
        "telegram_chat_id": None,
        "slack_webhook_url": None,
    }

    calendar_result = create_calendar_artifact(
        booking_id=booking_id,
        doctor_name=doctor["doctor_name"],
        speciality=doctor["speciality"],
        appointment_date=date,
        time_slot=slot,
        customer_name=name,
    )

    notification_result = send_booking_notifications(
        booking_id=booking_id,
        customer_name=name,
        customer_phone=phone,
        doctor_name=doctor["doctor_name"],
        appointment_date=date,
        time_slot=slot,
        channels=preferences.get("preferred_channels", ["sms", "whatsapp"]),
        telegram_chat_id=preferences.get("telegram_chat_id"),
        slack_webhook_url=preferences.get("slack_webhook_url"),
    )

    state["booking_id"] = booking_id

    channels_sent = ", ".join(notification_result.get("sent", [])) or "none"
    calendar_provider = calendar_result.get("provider", "unknown")
    calendar_location = calendar_result.get("event_link") or calendar_result.get("invite_path") or "not available"
    message = f"""✅ {tr(state.get("language", "en"), "booking_confirmed")}

                **Booking ID:** {booking_id}
                **Doctor:** {doctor['doctor_name']}
                **Date:** {date}
                **Time:** {slot}
                **Calendar ({calendar_provider}):** {calendar_location}
                **Notifications:** {channels_sent}

                {tr(state.get("language", "en"), "booking_thanks")}"""
    
    state["messages"].append({
        "role": "assistant",
        "content": message
    })

    state["available_options"] = []
    state["stage"] = "completed"

    return state


def cancelled_node(state: BookingState) -> BookingState:
    """Handle cancelled booking."""
    state["messages"].append({
        "role": "assistant",
        "content": tr(state.get("language", "en"), "cancelled"),
        "options": [tr(state.get("language", "en"), "book_again")]
    })

    state["available_options"] = [tr(state.get("language", "en"), "book_again")]
    state["stage"] = "cancelled"

    return state


def build_booking_graph():
    workflow = StateGraph(BookingState)

    # 1. Add Nodes
    workflow.add_node("greeting", greeting_node)
    workflow.add_node("select_speciality", select_speciality_node)
    workflow.add_node("select_doctor", select_doctor_node)
    workflow.add_node("select_date", select_date_node)
    workflow.add_node("select_slot", select_slot_node)
    workflow.add_node("confirm", confirm_node)
    workflow.add_node("collect_details", collect_details_node)
    workflow.add_node("completed", completed_node)
    workflow.add_node("cancelled", cancelled_node)

    # 2. Set Entry Point
    workflow.set_entry_point("greeting")

    # 3. Add Conditional Edges WITH MAPPING
    # Format: add_conditional_edges(source_node, routing_function, mapping_dict)
    
    # The greeting node routes based on user intent
    workflow.add_conditional_edges(
        "greeting",
        llm_router,
        {
            "greeting": "greeting",
            "select_speciality": "select_speciality",
            "cancelled": "cancelled"
        }
    )

    workflow.add_conditional_edges(
        "select_speciality",
        llm_router,
        {
            "select_speciality": "select_speciality",
            "select_doctor": "select_doctor"
        }
    )

    # Transition from doctor to date
    workflow.add_edge("select_doctor", "select_date")

    workflow.add_conditional_edges(
        "select_date",
        llm_router,
        {
            "select_date": "select_date",
            "select_slot": "select_slot"
        }
    )

    workflow.add_conditional_edges(
        "select_slot",
        llm_router,
        {
            "select_slot": "select_slot",
            "confirm": "confirm"
        }
    )

    workflow.add_conditional_edges(
        "confirm",
        llm_router,
        {
            "confirm": "confirm",
            "collect_details": "collect_details",
            "cancelled": "cancelled",
            "select_slot": "select_slot"
        }
    )
    
    workflow.add_edge("collect_details", "completed")
    
    # 4. Final Edges to END
    workflow.add_edge("completed", END)
    workflow.add_edge("cancelled", END)

    # 5. Compile with Checkpointer
    return workflow.compile(checkpointer=MemorySaver())
# Create the compiled graph
booking_graph = build_booking_graph()



def process_message(state: BookingState, user_message: str, thread_id: str = "default_session") -> BookingState:
    """Process a user message through the booking graph."""
    config = {"configurable": {"thread_id": thread_id}}
    state["language"] = detect_language_from_text(user_message, state.get("language", "en"))
    
    # Check if the graph is currently interrupted
    current_state = booking_graph.get_state(config)
    
    if current_state.tasks and current_state.tasks[0].interrupts:
        # Resume the graph with the user's message
        result = booking_graph.invoke(Command(resume=user_message), config=config)
    else:
        # No interrupt, so start/continue normally
        # Add user message to state (unless it's an initial trigger)
        if user_message.lower() != "hi" or state["messages"]:
            # Avoid duplicate user messages if already added
            if not state["messages"] or state["messages"][-1].get("content") != user_message:
                state["messages"].append({
                    "role": "user",
                    "content": user_message
                })
        # Run the graph
        result = booking_graph.invoke(state, config=config)
    
    # Update available_options and ensure message is in history
    snapshot = booking_graph.get_state(config)
    if snapshot.tasks and snapshot.tasks[0].interrupts:
        interrupt_value = snapshot.tasks[0].interrupts[0].value
        
        # Handle both dict and string interrupt values
        msg_content = ""
        options = []
        if isinstance(interrupt_value, dict):
            msg_content = interrupt_value.get("content", "")
            options = interrupt_value.get("available_options", [])
        else:
            msg_content = str(interrupt_value)
            
        # Ensure the interrupt message is in the chat history
        if msg_content:
            # Check if it was already added by the node
            last_msg_content = result["messages"][-1].get("content", "") if result["messages"] else ""
            if last_msg_content != msg_content:
                result["messages"].append({
                    "role": "assistant",
                    "content": msg_content,
                    "options": options
                })
            else:
                # If already added, just update it with options if missing
                result["messages"][-1]["options"] = options
            
        result["available_options"] = options
    else:
        # If not interrupted, use whatever set in state, or default to empty
        if "available_options" not in result:
            result["available_options"] = []
    
    return result


def process_platform_message(
    state: BookingState,
    platform: str,
    payload: dict,
    thread_id: str = "default_session",
) -> dict:
    """Handle platform payloads and return platform-formatted response."""
    _, text = parse_incoming_message(platform, payload)
    state["messaging_channel"] = (platform or "web").lower()
    next_state = process_message(state, text, thread_id=thread_id)
    state.clear()
    state.update(next_state)

    last_assistant = ""
    for msg in reversed(next_state.get("messages", [])):
        if msg.get("role") == "assistant":
            last_assistant = msg.get("content", "")
            break

    return format_outgoing_message(
        platform,
        last_assistant,
        next_state.get("available_options", []),
    )