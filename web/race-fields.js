import {h,optionTags} from './ui.js';

const another='Another ethnicity';
const ethnicities={
  'American Indian or Alaska Native':['Alaska Native','Aleut','Apache','Blackfeet','Cherokee','Chippewa','Choctaw','Creek','Inupiat','Iroquois','Lumbee','Maya','Nahua','Navajo','Pueblo','Quechua','Sioux','Yup’ik'],
  'Asian':['Afghan','Asian Indian','Bangladeshi','Bhutanese','Burmese','Cambodian','Chinese','Filipino','Hmong','Indonesian','Japanese','Kazakh','Korean','Laotian','Malaysian','Mongolian','Nepali','Pakistani','Singaporean','Sri Lankan','Taiwanese','Thai','Uzbek','Vietnamese'],
  'Black or African American':['African American','Barbadian','Cameroonian','Congolese','Eritrean','Ethiopian','Ghanaian','Haitian','Jamaican','Kenyan','Liberian','Nigerian','Senegalese','Sierra Leonean','Somali','South African','Sudanese','Trinidadian and Tobagonian','Ugandan','Zimbabwean'],
  'Middle Eastern or North African':['Algerian','Armenian','Assyrian','Egyptian','Emirati','Iranian','Iraqi','Israeli','Jordanian','Kurdish','Kuwaiti','Lebanese','Libyan','Moroccan','Palestinian','Saudi','Syrian','Tunisian','Turkish','Yemeni'],
  'Native Hawaiian or Other Pacific Islander':['Chamorro','Chuukese','Fijian','Marshallese','Native Hawaiian','Palauan','Papua New Guinean','Samoan','Tahitian','Tongan'],
  'White':['Albanian','Australian','Austrian','Belgian','British','Canadian','Croatian','Czech','Danish','Dutch','English','Finnish','French','German','Greek','Hungarian','Irish','Italian','Norwegian','Polish','Portuguese','Romanian','Russian','Scottish','Serbian','Spanish','Swedish','Swiss','Ukrainian','Welsh'],
};
const latinAmerican=['Argentinian','Bolivian','Brazilian','Chilean','Colombian','Costa Rican','Cuban','Dominican','Ecuadorian','Guatemalan','Honduran','Mexican','Nicaraguan','Panamanian','Paraguayan','Peruvian','Puerto Rican','Salvadoran','Uruguayan','Venezuelan'];
// These two answers do not point to one region, so they offer every group.
const broadRaces=['Two or more races','Another race'];
const races=[['','Select race'],...Object.keys(ethnicities),...broadRaces,['decline','Prefer not to disclose']];

// Only a specific or broad race opens the ethnicity list; blank and declined answers keep it closed.
function ethnicityGroups(race) {
  if(!race||race==='decline')return [];
  if(!ethnicities[race])return [...Object.entries(ethnicities),['Latin American',latinAmerican]];
  return ['American Indian or Alaska Native','Black or African American','White'].includes(race)?
    [[race,ethnicities[race]],['Latin American',latinAmerican]]:[[race,ethnicities[race]]];
}

// A saved answer outside the list stays selectable, so opening the profile never drops it.
function ethnicityOptions(race,selected) {
  const groups=ethnicityGroups(race);
  if(!groups.length)return `<option value="">${race==='decline'?'Not needed':'Select race first'}</option>`;
  const listed=selected===another||groups.some(([,names])=>names.includes(selected));
  const lists=groups.length===1?optionTags(groups[0][1],selected):
    groups.map(([label,names])=>`<optgroup label="${h(label)}">${optionTags(names,selected)}</optgroup>`).join('');
  return `<option value="">Select ethnicity</option>${selected&&!listed?optionTags([selected],selected):''}${lists}${optionTags([another],selected)}`;
}

// Race and its ethnicity share one space in the disclosures grid.
export function raceFields(preferences) {
  const race=preferences.race||'',ethnicity=preferences.ethnicity||'';
  const known=races.some(choice=>(Array.isArray(choice)?choice[0]:choice)===race);
  return `<div class="race-fields"><label for="profile-race">Race<select id="profile-race" name="race">${optionTags(known?races:[...races,race],race)}</select></label>
    <label for="profile-ethnicity">Ethnicity<select id="profile-ethnicity" name="ethnicity" ${ethnicityGroups(race).length?'':'disabled'}>${ethnicityOptions(race,ethnicity)}</select></label></div>`;
}

// A new race keeps the ethnicity only when it is also on that race's list.
export function bindRace(form) {
  form.addEventListener('change',event=>{
    if(event.target.name!=='race')return;
    const race=event.target.value,select=form.elements.namedItem('ethnicity'),groups=ethnicityGroups(race);
    const kept=groups.some(([,names])=>names.includes(select.value))?select.value:'';
    select.innerHTML=ethnicityOptions(race,kept);
    select.disabled=!groups.length;
  });
}
