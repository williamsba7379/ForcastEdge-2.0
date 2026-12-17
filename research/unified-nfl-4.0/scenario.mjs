// Separate hypothetical QB scenario, never modifies B-FO or Select output.
export function scenario(game,side,delta){
 if(!["away","home"].includes(side)||!Number.isFinite(delta)||game.research_only!==true||game.wager!=="NO BET")throw Error("invalid scenario");
 const a=game.adjustments;
 if(a?.first_order?.qb_availability!==0||a?.second_order?.qb_x_opp_disruption!==0||a?.second_order?.receivers_x_qb!==0)throw Error("existing QB effect or unknown attribution");
 return {game_id:game.game_id,side,delta,kind:"HYPOTHETICAL_ONLY",confirmed:false,apply_to_engine:false,wager:"NO BET"};
}
